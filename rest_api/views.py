from urllib.request import parse_http_list
from uuid import UUID

from rest_framework import viewsets, permissions, status
from rest_framework.authentication import TokenAuthentication
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from drf_spectacular.utils import OpenApiParameter, PolymorphicProxySerializer, extend_schema, extend_schema_view
from .logging import RequestIPLoggingMixin

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .models_serializers import GuestSerializer, LockSerializer, RoomSerializer, GuestCarSerializer, VehiclePlateSerializer, PlateTypeSerializer, WristbandAccessSerializer
from .schema_serializers import (
    EmptySerializer,
    GuestByLockQuerySerializer,
    GuestCarCreateRequestSerializer,
    GuestCreateRequestSerializer,
    GuestListQuerySerializer,
    GuestNotFoundSerializer,
    LockTasksAcceptedSerializer,
    LockTasksResultSerializer,
    RoomCreateRequestSerializer,
)

from guest.models import BackgroundJob, Guest, GuestCar, Regime, GuestRegime, GuestType
from guest.background_jobs import create_close_bands_job
from guest.lock_tasks_jobs import format_lock_tasks_report, queue_lock_tasks
from guest.wristband_models import Wristband, WristbandAccess, WristbandAccessPoint, WristbandAccessZone, WristbandType
from bookings.models import GuestUser, Form
#from web.models import ProjectUser, Lock, Room
from web.models import Project, ProjectUser, Room, ProjectLockUser
from web.models_lock import Lock, LockCodeExtId
from web.lock_lib import get_record_type
from sensibo.models import ProjectSensiboUser
from contents.models import PointOfSale
from connector.models import ProjectStripeUser, ProjectCarUser
from vehicle_access.models import PlateType, VehiclePlate
from padword.commons import new_ui_slug, reverse_cardkey, timestamp_to_date, get_float, get_int, get_or_none
from padword.commons import get_today_ini, get_today_end
from connector.libstripe import ShStripe

from datetime import datetime, timedelta, date, time

import logging
import pytz

logger = logging.getLogger(__name__)


@extend_schema_view(list=extend_schema(parameters=[GuestListQuerySerializer]))
class GuestViewSet(RequestIPLoggingMixin, viewsets.ModelViewSet):
    """
    API endpoint that allows users to be viewed or edited.
    """
    #queryset = Guest.objects.all()
    queryset = Guest.objects.none()
    serializer_class = GuestSerializer
    permission_classes = [IsAuthenticated,]

    def serialize_guest(self, item):
        if item != None:
            return Response(GuestSerializer(item, many=False).data)
        return Response({"error": True})

    def get_queryset(self):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            logger.info("[{}]: \"Guest list\"".format(self.request.user))
            return Guest.objects.filter(project_id=pu.project_uuid, deleted=False)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Guest.objects.none()

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        if self.action != "list":
            return queryset

        params = GuestListQuerySerializer(data=self.request.query_params.dict())
        params.is_valid(raise_exception=True)
        date_lookups = {
            "check_in_from": "check_in__date__gte",
            "check_in_to": "check_in__date__lte",
            "check_out_from": "check_out__date__gte",
            "check_out_to": "check_out__date__lte",
        }
        return queryset.filter(**{
            date_lookups[name]: value for name, value in params.validated_data.items()
        }).prefetch_related('cars__plate_type')

    def get_project_guest(self, guest_uuid):
        """Return a guest only when it belongs to the authenticated project."""
        pu = ProjectUser.objects.get(username=self.request.user.username)
        return Guest.objects.get(UUID=guest_uuid, project_id=pu.project_uuid)

    def _booking_date_error(self, *, project_id, room_number, check_in, check_out, requested_at):
        project = Project.objects.filter(uuid=project_id).first() or Project()
        room = Room.objects.filter(project_uuid=project_id, number=room_number).first()
        timezone_name = (room and room.time_zone_name) or project.time_zone_name
        if timezone_name:
            booking_timezone = pytz.timezone(timezone_name)
        else:
            # Project offsets encode fractions of an hour, so +05:50 means UTC+05:30.
            offset_hours = float((project.time_zone or "+00:00").replace(":", "."))
            booking_timezone = pytz.FixedOffset(round(offset_hours * 60))

        # Guest dates store local clock times even when Django supplies a timezone on read.
        try:
            local_check_in = booking_timezone.localize(check_in.replace(tzinfo=None), is_dst=None)
            local_check_out = booking_timezone.localize(check_out.replace(tzinfo=None), is_dst=None)
        except pytz.InvalidTimeError:
            return "Check-in and check-out must be valid, unambiguous local times."

        grace_minutes = project.check_in_grace_minutes
        if grace_minutes != -1 and requested_at - local_check_in > timedelta(minutes=grace_minutes):
            unit = "minute" if grace_minutes == 1 else "minutes"
            return f"Check-in cannot be more than {grace_minutes} {unit} before the request time."
        if local_check_out <= requested_at:
            return "Check-out must be after the request time."
        if local_check_out <= local_check_in:
            return "Check-out must be after check-in."
        return None

    @extend_schema(
        request=GuestCreateRequestSerializer,
        responses={201: GuestSerializer},
        description=(
            "Crea un huésped. El margen de check-in anterior a la solicitud se configura por proyecto "
            "(5 minutos por defecto, -1 para quitar el límite). "
            "El check-out debe ser posterior tanto a la solicitud como al check-in. "
            "Se aplica la zona horaria del alojamiento. "
            "`plate_type` es un código definido para el proyecto."
        ),
    )
    def create(self, request):
        try:
            requested_at = timezone.now()
            pu = ProjectUser.objects.get(username=self.request.user.username)
            data = {
                "UUID": new_ui_slug(Guest, "UUID"),
                "name": request.POST.get('name', ""),
                "surname": request.POST.get('surname', ""),
                "language": request.POST.get('language', ""),
                "mobile": request.POST.get('mobile', ""),
                "email": request.POST.get('email', ""),
                "room": request.POST.get('room', ""),
                "ext_id": request.POST.get('ext_id', ""),
                "check_in": datetime.strptime(request.POST.get('check_in', ""), "%Y-%m-%d %H:%M"),
                "check_out": datetime.strptime(request.POST.get('check_out', ""), "%Y-%m-%d %H:%M"),
                "project_id": pu.project_uuid,
            }

            date_error = self._booking_date_error(
                project_id=pu.project_uuid, room_number=data["room"],
                check_in=data["check_in"], check_out=data["check_out"], requested_at=requested_at,
            )
            if date_error:
                return Response(
                    data={'error': 'true', 'msg': date_error},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            #print(data)
            lock_code = request.POST.get("lock_code", "")
            # ``plates`` is kept for backwards compatibility.  New clients can
            # send a single optional ``plate`` value instead.
            plates = request.POST.get("plate", request.POST.get("plates", ""))
            plate_type_code = request.POST.get("plate_type", "")
            regime = request.POST.get("regime", "")   

            if len(data["mobile"]) < 9 and lock_code == "":
                msg = "Mobile is required and must be at least 9 characters long!"
                logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                return Response(data={'error': 'true', 'msg': msg}, status=status.HTTP_400_BAD_REQUEST)

            plate_type = None
            if plates and plate_type_code:
                plate_type = PlateType.objects.available_for_project(
                    pu.project_uuid
                ).filter(code=plate_type_code).first()
                if plate_type is None:
                    return Response(
                        data={'error': 'true', 'msg': 'Plate type not found!'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            serializer = self.serializer_class(data=data)
            if serializer.is_valid():
                guest = Guest.objects.create(**data)
                logger.info("[{}]: \"Guest {} {} created\"".format(self.request.user, guest.name, guest.surname))

                lock_code_err = guest.add_all_key_code() if lock_code == "" else guest.add_all_key_code(lock_code)

                # Plate types are identified by a code defined in this project.
                if plates:
                    guest.add_plates(plates, plate_type=plate_type)

                guest_data = self.serializer_class(guest).data
                guest_data["lock_code_err"] = lock_code_err if "error" in lock_code_err.lower() else ""

                #Gestión de régimen
                guest.update_regime(regime)

                logger.info("[{}]: \"Guest key codes {} {} created\"".format(self.request.user, guest.name, guest.surname))
                return Response(data=guest_data, status=status.HTTP_201_CREATED)
            else:
                logger.error("[{}]: \"Bad request!\"".format(self.request.user))
                return Response(data=serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': "Bad request!"}, status=status.HTTP_400_BAD_REQUEST)

    def retrieve(self, request, pk=None):
        try:
            guest = self.get_project_guest(pk)
            logger.info("[{}]: \"Guest {} {} retrieved\"".format(self.request.user, guest.name, guest.surname))
            return Response(self.serializer_class(guest).data, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': "Bad request!"}, status=status.HTTP_400_BAD_REQUEST)

    def destroy(self, request, pk=None):
        try:
            guest = self.get_project_guest(pk)
            guest_name = "{} {}".format(guest.name, guest.surname)
            GuestUser.delete_by_guest(guest.UUID)
            guest.delete_all()
            #guest.delete_soft()
            logger.info("[{}]: \"Guest {} destroyed\"".format(self.request.user, guest_name))
            return Response(data={'error': 'false'}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': 'Bad request!'}, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(
        description=(
            "Actualiza un huésped. Si cambia alguna fecha, se aplica el margen de check-in configurado "
            "en el proyecto (5 minutos por defecto, -1 para quitar el límite). "
            "El check-out debe ser posterior tanto a la solicitud como al check-in. "
            "Se aplica la zona horaria del alojamiento."
        ),
    )
    def update(self, request, pk=None):
        try:
            requested_at = timezone.now()
            guest = self.get_project_guest(pk)
            update_dates = False
            update_codes = False
            data = {}
            if "name" in request.POST:
                guest.name = request.POST["name"]
            if "surname" in request.POST:
                guest.surname = request.POST["surname"]
            if "language" in request.POST:
                guest.language = request.POST["language"]
            if "mobile" in request.POST and request.POST["mobile"] != guest.mobile:
                if len(request.POST["mobile"]) < 9:
                    msg = "Mobile is required and must be at least 9 characters long!"
                    logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                    return Response(data={'error': 'true', 'msg': msg}, status=status.HTTP_400_BAD_REQUEST)
                else:
                    guest.mobile = request.POST["mobile"]
                    update_codes = True
            if "email" in request.POST:
                guest.email = request.POST["email"]
            if "ext_id" in request.POST:
                guest.ext_id = request.POST["ext_id"]
            if "check_in" in request.POST and request.POST["check_in"] != datetime.strftime(guest.check_in, "%Y-%m-%d %H:%M"):
                guest.check_in = datetime.strptime(request.POST["check_in"], "%Y-%m-%d %H:%M")
                update_dates = True
            if "check_out" in request.POST and request.POST["check_out"] != datetime.strftime(guest.check_out, "%Y-%m-%d %H:%M"):
                guest.check_out = datetime.strptime(request.POST["check_out"], "%Y-%m-%d %H:%M")
                update_dates = True

            room_number = request.POST.get("room", guest.room)
            if update_dates:
                date_error = self._booking_date_error(
                    project_id=guest.project_id, room_number=room_number,
                    check_in=guest.check_in, check_out=guest.check_out, requested_at=requested_at,
                )
                if date_error:
                    return Response(
                        data={'error': 'true', 'msg': date_error},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            if room_number != guest.room:
                guest.change_room(room_number)
                #guest.change_sensibo_devices(request.POST["room"])
            guest.save()

            #Gestión de matrículas
            if "plates" in request.POST:
                guest.add_plates(request.POST["plates"])
 
            #Gestión de matrículas
            if "regime" in request.POST:
                guest.update_regime(request.POST["regime"])

            guest_data = self.serializer_class(guest).data
            codes_err = ""
            if update_dates:
                lock_card_err = guest.change_all_key_card_date()
                lock_code_err = guest.change_all_key_code_date()
                guest_data["lock_card_err"] = lock_card_err if "error" in lock_card_err.lower() else ""
                guest_data["lock_code_err"] = lock_code_err if "error" in lock_code_err.lower() else ""
                codes_err = guest_data["lock_code_err"]

            log_str = "[{}]: \"Guest {} {} updated\"".format(self.request.user, guest.name, guest.surname)
            log_str += " (dates modified=\"{}\" - mobile modified=\"{}\" - code err=\"{}\")".format(update_dates, update_codes, codes_err)
            log_str += " <br/>(POST=\"{}\")".format(request.POST)
            logger.info(log_str)
            return Response(guest_data, status=status.HTTP_200_OK)
            #return Response(self.serializer_class(guest).data, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': 'Bad request!'}, status=status.HTTP_400_BAD_REQUEST)
        #response = {'message': 'Update function is not offered in this path.'}
        #return Response(response, status=status.HTTP_403_FORBIDDEN)

    def partial_update(self, request, pk=None):
        logger.error("[{}]: \"Partial update function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Update function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    @action(detail=False, methods=['post'])
    def soft_delete_before_checkout(self, request):
        """Soft-delete this project's active guests checked out before a date."""
        try:
            value = request.data.get('check_out_before', request.data.get('date', ''))
            if not value:
                return Response(
                    {'error': True, 'msg': 'check_out_before is required!'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            cutoff = parse_datetime(str(value).replace('_', ' '))
            if cutoff is None:
                parsed_date = parse_date(str(value))
                if parsed_date is None:
                    return Response(
                        {'error': True, 'msg': 'Invalid check_out_before date!'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                cutoff = datetime.combine(parsed_date, time.min)
            if timezone.is_naive(cutoff):
                cutoff = timezone.make_aware(cutoff, timezone.get_current_timezone())

            project_user = ProjectUser.objects.get(username=request.user.username)
            guests = Guest.objects.filter(
                project_id=project_user.project_uuid,
                deleted=False,
                check_out__lt=cutoff,
            ).prefetch_related('cars__plate_type')
            deleted_count = 0
            deleted_guests = []
            for guest in guests:
                guest_data = self.serializer_class(guest).data
                delete_log = guest.delete_soft()
                guest_data['deleted'] = True
                guest_data['delete_soft_log'] = delete_log
                deleted_guests.append(guest_data)
                deleted_count += 1

            logger.info(
                "[{}]: \"Soft-deleted {} guests checked out before {}\"".format(
                    request.user, deleted_count, cutoff.isoformat()
                )
            )
            return Response(
                {
                    'error': False,
                    'guests_deleted': deleted_count,
                    'deleted_guests': deleted_guests,
                    'check_out_before': cutoff.isoformat(),
                },
                status=status.HTTP_200_OK,
            )
        except ProjectUser.DoesNotExist:
            logger.error("[{}]: \"Project user not found!\"".format(request.user))
            return Response(
                {'error': True, 'msg': 'Permission denied!'},
                status=status.HTTP_403_FORBIDDEN,
            )
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(request.user, str(e)))
            return Response(
                {'error': True, 'msg': 'Bad request!'},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @extend_schema(
        parameters=[GuestByLockQuerySerializer],
        responses=PolymorphicProxySerializer(
            component_name='GuestByLockResponse',
            serializers=[GuestSerializer, GuestNotFoundSerializer],
            resource_type_field_name=None,
        ),
        description=(
            "Devuelve la reserva no eliminada con el check-in más reciente para una habitación "
            "del proyecto a la que está asignada directamente la cerradura. "
            "La consulta abarca todas las fechas."
        ),
    )
    @action(detail=False, methods=['get'], url_path='by-lock')
    def by_lock(self, request):
        params = GuestByLockQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)

        not_found = {'error': True, 'msg': 'Guest not found!'}
        try:
            project_user = ProjectUser.objects.get(username=request.user.username)
        except (ProjectUser.DoesNotExist, ProjectUser.MultipleObjectsReturned):
            return Response(not_found)

        project_uuid = project_user.project_uuid
        if not project_uuid:
            return Response(not_found)

        matching_locks = Lock.objects.filter(
            uuid=params.validated_data['lock_id'],
            project_uuid=project_uuid,
            room=OuterRef('number'),
        )
        # Room and Guest can be routed to different databases.
        room_numbers = list(
            Room.objects.filter(project_uuid=project_uuid)
            .exclude(number__in=('', '*'))
            .filter(Exists(matching_locks))
            .values_list('number', flat=True)
        )
        guest = Guest.objects.filter(
            project_id=project_uuid, room__in=room_numbers, deleted=False
        ).order_by('-check_in', '-check_out', '-pk').first()
        if guest is None:
            return Response(not_found)
        return Response(self.get_serializer(guest).data)

    @action(detail=False, methods=['get'])
    def get_locks(self, request):
        try:
            guest = self.get_project_guest(request.GET["UUID"])
            logger.info("[{}]: \"Get locks of guest {} {}\"".format(self.request.user, guest.name, guest.surname))
            return Response(guest.get_locks_json(), status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def get_in_house(self, request):
        try:
            guest = self.get_queryset().get(UUID=request.GET["UUID"])
            logger.info("[{}]: \"Get in-house status of guest {} {}\"".format(
                self.request.user, guest.name, guest.surname
            ))
            return Response({"in_house": guest.in_house}, status=status.HTTP_200_OK)
        except Guest.DoesNotExist:
            return Response(
                {"error": True, "msg": "Guest not found!"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(
                {"error": True, "msg": "Bad request!"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=False, methods=['get'])
    def get_keycodes_status(self, request):
        try:
            guest = self.get_queryset().get(UUID=request.GET["UUID"])
            keycodes_status = guest.keycodes_status
            keycodes_status["has_code"] = not keycodes_status["has_empty_code"]
            logger.info("[{}]: \"Get key code status of guest {} {}\"".format(
                self.request.user, guest.name, guest.surname
            ))
            return Response(keycodes_status, status=status.HTTP_200_OK)
        except Guest.DoesNotExist:
            return Response(
                {"error": True, "msg": "Guest not found!"},
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(
                {"error": True, "msg": "Bad request!"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=False, methods=['post'])
    def update_lock_code(self, request):
        try:
            guest_uuid = request.POST["UUID"]
            code = request.POST["lock_code"]
            guest = self.get_project_guest(guest_uuid)
            codes_err = guest.change_all_key_code(code)

            if "Error" in codes_err:
                logger.error("[{}]: \"{}\"".format(self.request.user, codes_err))
                return Response(data={'error': 'true', 'msg': codes_err}, status=status.HTTP_400_BAD_REQUEST)

            logger.info("[{}]: \"Update code ({}) to guest {} {}\"".format(self.request.user, code, guest.name, guest.surname))
            return Response(guest.get_locks_passcode_json(), status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def add_card(self, request):
        try:
            guest_uuid = request.POST["UUID"]
            code = reverse_cardkey(request.POST["card"])
            guest = self.get_project_guest(guest_uuid)
            guest.add_all_key_card(code)
            logger.info("[{}]: \"Added card to guest {} {}\"".format(self.request.user, guest.name, guest.surname))
            return Response(guest.get_locks_json(), status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def remove_card(self, request):
        try:
            guest_uuid = request.POST["UUID"]
            code = reverse_cardkey(request.POST["card"])
            guest = self.get_project_guest(guest_uuid)
            guest.remove_all_key_cards(code)
            logger.info("[{}]: \"Removed card of guest {} {}\"".format(self.request.user, guest.name, guest.surname))
            return Response(guest.get_locks_json(), status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def get_pwa_url(self, request):
        try:
            guest_uuid = request.GET["UUID"]
            guest = self.get_project_guest(guest_uuid)
            logger.info("[{}]: \"Get PWA url of guest {} {}\"".format(self.request.user, guest.name, guest.surname))
            pwa_url = guest.pwa_link
            return Response({'link': '{}'.format(pwa_url)}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def get_guest_by_ext_id(self, request):
        try:
            guest_ext_id = request.GET["ext_id"]
            pu = ProjectUser.objects.get(username=self.request.user.username)
            guest = Guest.objects.filter(
                project_id=pu.project_uuid, ext_id=guest_ext_id
            ).first()
            if guest == None:
                logger.error("[{}]: \"Guest not found! - ext_id: {}\"".format(self.request.user, guest_ext_id))
                return Response({"error": True, 'msg': 'Guest not found!'})
            if guest.deleted:
                logger.error("[{}]: \"Guest deleted! - ext_id: {}\"".format(self.request.user, guest_ext_id))
                return Response({"error": True, 'msg': 'This guest is removed!'})
            logger.info("[{}]: \"Get guest {} {} by ext_id {}\"".format(self.request.user, guest.name, guest.surname, guest_ext_id))

            guest_data = self.serializer_class(guest).data
            #guest_data["lock_code"] = guest.lock_code 
            return Response(guest_data, status=status.HTTP_200_OK)
            #return Response(self.serializer_class(guest).data, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def get_all_guest_by_ext_id(self, request):
        try:
            guest_ext_id = request.GET["ext_id"]
            pu = ProjectUser.objects.get(username=self.request.user.username)
            guest_list = Guest.objects.filter(
                project_id=pu.project_uuid, ext_id=guest_ext_id
            ).prefetch_related('cars__plate_type')
            logger.info("[{}]: \"Get all guest by ext_id {}\"".format(self.request.user, guest_ext_id))
            return Response(GuestSerializer(guest_list, many=True).data, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def get_locks_by_ext_id(self, request):
        try:
            guest_ext_id = request.GET["ext_id"]
            pu = ProjectUser.objects.get(username=self.request.user.username)
            guest = Guest.objects.filter(
                project_id=pu.project_uuid, ext_id=guest_ext_id
            ).first()
            if guest == None:
                logger.error("[{}]: \"Guest not found!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Guest not found!'})
            logger.info("[{}]: \"Get locks of guest {} {}\"".format(self.request.user, guest.name, guest.surname))
            return Response(guest.get_locks_json(), status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def add_credit(self, request):
        try:
            amount = get_float(request.POST["amount"])
            amount = get_int(round(amount, 2) * 100)
            code = reverse_cardkey(request.POST["card"])

            band = Wristband.objects.filter(code=code).first()
            if band == None:
                logger.error("[{}]: \"Band not found!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Band not found!'})
            guest = band.guest
            if not guest.have_valid_booking():
                logger.error("[{}]: \"Guest do not have a valid booking!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Guest do not have a valid booking!'})
            psu = ProjectStripeUser.objects.filter(project_uuid=guest.project_id).first()
            if psu is None:
                logger.error("[{}]: \"Api Key not found!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Api Key not found!'})

            guest_name = "{} {}".format(guest.name, guest.surname)
            gs = guest.stripe
            gc = guest.card

            st = ShStripe(psu.api_key)
            obj_id = st.create_stripe_payment_intent(gs.stripe_id, gs.payment_method, amount, gc.code, "eur")
            if obj_id == "" or obj_id == None:
                logger.error("[{}]: \"Payment error!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Payment error!'})

            logger.info("[{}]: \"Added credit to card {} of guest {}\"".format(self.request.user, code, guest_name))
            return Response({"error": False, "msg": "Credit added successfully to guest: {}!".format(guest_name)}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def create_with_band(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            name = request.POST.get("name", "")                 #req
            surname = request.POST.get("surname", "")           #opt
            band_code = request.POST.get("band_code", "")       #opt
            user_regime = request.POST.get("user_regime", "")   #req
            user_type = request.POST.get("user_type", "")       #opt
            check_out = request.POST.get('check_out', "")         #opt
            band_type = request.POST.get('band_type', "")         #opt

            if pu == None or pu.project == None:
                logger.error("[{}]: \"Permission denied!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Permission denied!'})

            #if name == "" or band_code == "" or user_regime == "":
            if name == "" or user_regime == "":
                logger.error("[{}]: \"name and user_regime are required!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'name, band_code and user_type are required!'})

            reg = Regime.objects.filter(code=user_regime).first()
            if reg == None:
                logger.error("[{}]: \"User regime not found!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'User type not found!'})

            guest_type = ""
            if user_type != "":
                gt = GuestType.objects.filter(code=user_type).first()
                if gt == None:
                    logger.error("[{}]: \"User type not found!\"".format(self.request.user))
                    return Response({"error": True, 'msg': 'User type not found!'})
                guest_type = gt.uuid 

            b_code = reverse_cardkey(band_code)
            if band_code != "":
                band = Wristband.objects.filter(code=b_code).first()
                if band != None:
                    logger.error("[{}]: \"Band {} assignated to another user!\"".format(self.request.user, band_code))
                    return Response({"error": True, 'msg': f'Band {band_code} assignated to another user!'})

            #c_out = datetime.strptime(check_out, "%Y-%m-%d %H:%M:%S") if check_out != "" else get_today_end()
            if check_out != "":
                c_out = datetime.strptime(check_out, "%Y-%m-%d %H:%M:%S")
            else:
                c_out = get_today_end() 
                c_out = (c_out + timedelta(days=1)).replace(hour=1, minute=0, second=0, microsecond=0)
            c_in = pu.project.local_date(datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
            data = { 
                "UUID": new_ui_slug(Guest, "UUID"), 
                "name": name, 
                "surname": surname, 
                "check_in": c_in,
                "check_out": c_out,
                "guest_type": guest_type,
                "project_id": pu.project_uuid, 
            }
            guest = Guest.objects.create(**data)
            logger.info("[{}]: \"Guest {} created\"".format(self.request.user, guest.name))

            gr, created = GuestRegime.objects.get_or_create(regime=reg, guest=guest)
            logger.info("[{}]: \"Guest Regime {} created\"".format(self.request.user, guest.name))

            #bt = WristbandType.objects.filter(code="03").first()
            bt = WristbandType.objects.filter(code=band_type).first() if band_type != "" else None
            datab = {"code": b_code, "name": name, "guest": guest, "type": bt}
            band = Wristband.objects.create(**datab)
            logger.info("[{}]: \"Band {}: {} (reverse: {})created\"".format(self.request.user, guest.name, band_code, b_code))

            return Response(data={'error': 'false', 'msg': "Band added successfully!"}, status=status.HTTP_201_CREATED)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': "Bad request!"}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'])
    def close_bands(self, request):
        try:
            from guest.wristband_lib import close_band_by_regime_and_soft_remove

            pu = ProjectUser.objects.get(username=self.request.user.username)
            if pu == None or pu.project == None:
                logger.error("[{}]: \"Permission denied!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Permission denied!'})

            start_date = request.POST.get('start_date', "")         
            end_date = request.POST.get('end_date', "")         
            today = date.today()
            if start_date == "":
                start_date = datetime.combine(today, time.min)
            if end_date == "":
                end_date = datetime.combine(today, time.max)
                #end_date = datetime.combine(today + timedelta(days=1), time(hour=1))
 
            resp = close_band_by_regime_and_soft_remove(pu.project, start_date.replace("_"," "), end_date.replace("_"," "))
            logger.info("[{}]: \"Bands closed {}-{}\"".format(self.request.user, start_date, end_date))
            return Response(data={'error': 'false', 'guests_closed': resp}, status=status.HTTP_201_CREATED)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': "Bad request!"}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'])
    def close_bands_async(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            if pu == None or pu.project == None:
                logger.error("[{}]: \"Permission denied!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Permission denied!'})

            start_date = request.data.get('start_date', "")
            end_date = request.data.get('end_date', "")

            job = create_close_bands_job(
                pu.project,
                self.request.user.username,
                start_date,
                end_date,
            )
            logger.info("[{}]: \"Close bands job {} created\"".format(self.request.user, job.id))
            return Response(
                data={
                    'error': 'false',
                    'msg': 'Job created',
                    'job_id': job.id,
                    'job_uuid': job.uuid,
                    'status': job.status,
                },
                status=status.HTTP_202_ACCEPTED,
            )
        except ValueError as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': "Bad request!"}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def background_job_status(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            if pu == None or pu.project == None:
                logger.error("[{}]: \"Permission denied!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Permission denied!'})

            job_id = request.GET.get('job_id', "")
            if job_id == "":
                return Response(data={'error': 'true', 'msg': "job_id is required!"}, status=status.HTTP_400_BAD_REQUEST)

            jobs = BackgroundJob.objects.filter(project_uuid=pu.project_uuid)
            if job_id.isdigit():
                job = jobs.filter(id=int(job_id)).first()
            else:
                job = jobs.filter(uuid=job_id).first()

            if job == None:
                return Response(data={'error': 'true', 'msg': "Job not found!"}, status=status.HTTP_404_NOT_FOUND)

            return Response(
                data={
                    'error': 'false',
                    'job_id': job.id,
                    'job_uuid': job.uuid,
                    'job_type': job.job_type,
                    'status': job.status,
                    'params': job.params,
                    'result': job.result,
                    'error_message': job.error_message,
                    'attempts': job.attempts,
                    'created_at': job.created_at,
                    'started_at': job.started_at,
                    'finished_at': job.finished_at,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': "Bad request!"}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'])
    def bands_daily(self, request):
        try:
            from guest.wristband_lib import get_daily_close_bands, get_daily_open_bands

            pu = ProjectUser.objects.get(username=self.request.user.username)
            if pu == None or pu.project == None:
                logger.error("[{}]: \"Permission denied!\"".format(self.request.user))
                return Response({"error": True, 'msg': 'Permission denied!'})

            start_date = request.POST.get('start_date', "")         #req
            end_date = request.POST.get('end_date', "")         #req
            today = date.today()
            if start_date == "":
                start_date = datetime.combine(today, time.min)
            if end_date == "":
                end_date = datetime.combine(today, time.max)
            #if date == "":
            #    logger.error("[{}]: \"Date field is required!\"".format(self.request.user))
            #    return Response({"error": True, 'msg': 'Date field is required!'})

            band_list_open = get_daily_open_bands(pu.project_uuid, start_date.replace("_", " "), end_date.replace("_", " "))
            band_list_close = get_daily_close_bands(pu.project_uuid, start_date.replace("_", " "), end_date.replace("_", " "))
            logger.info(f"[{self.request.user}]: \"Bands {start_date}-{end_date} daily\"")
            return Response(data={'band_list_open':band_list_open, 'band_list_close':band_list_close}, status=status.HTTP_201_CREATED)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': "Bad request!"}, status=status.HTTP_400_BAD_REQUEST)


class LockViewSet(RequestIPLoggingMixin, viewsets.ModelViewSet):
    """
    API endpoint that allows users to be viewed or edited.
    """
    queryset = Lock.objects.none()
    serializer_class = LockSerializer
    permission_classes = [IsAuthenticated,]

    def serialize_lock(self, item):
        if item != None:
            return Response(LockSerializer(item, many=False).data)
        return Response({"error": True})

    def get_queryset(self):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            logger.info("[{}]: \"Lock list\"".format(self.request.user))
            return Lock.objects.filter(project_uuid=pu.project_uuid)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Lock.objects.none()

    def create(self, request):
        logger.error("[{}]: \"Create function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Create function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def retrieve(self, request, pk=None):
        logger.error("[{}]: \"Retrieve function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Retrieve function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def destroy(self, request, pk=None):
        logger.error("[{}]: \"Destroy function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Destroy function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def update(self, request, pk=None):
        logger.error("[{}]: \"Update function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Update function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def partial_update(self, request, pk=None):
        logger.error("[{}]: \"Partial update function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Update function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    @action(detail=False, methods=['get'])
    def get_passcodes(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            #lock_list = Lock.objects.filter(uuid = request.GET["uuid"], project_uuid=pu.project_uuid)
            #for l in lock_list:
            #    print("{} {}".format(l.project_uuid, l.uuid))
            lock = Lock.objects.get(uuid = request.GET["uuid"], project_uuid = pu.project_uuid)
            code_list = lock.get_all_passcodes()
            c_list = []
            for c in code_list:
                dic = {"uuid":c["lockId"],"code_id":c["keyboardPwdId"],"startDate":c["startDate"],"endDate":c["endDate"],"type":c["keyboardPwdType"],"passcode":c["keyboardPwd"]}
                c_list.append(dic)
            logger.info("[{}]: \"Get passcode of lock {}\"".format(self.request.user, lock.uuid))
            return Response(c_list, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def get_passcode_by_ext_id(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            ext_id = request.GET["ext_id"]
            lcei = LockCodeExtId.objects.filter(project_uuid=pu.project_uuid, ext_id=ext_id).first()
            if lcei == None:
                logger.error("[{}]: \"External code not found!\"".format(self.request.user))
                return Response({"error": True, "msg": "External code not found!"})
            lock = Lock.objects.get(uuid = lcei.lock_uuid, project_uuid = pu.project_uuid)
            code_list = lock.get_all_passcodes()
            c_list = []
            for c in code_list:
                if c["keyboardPwd"] == lcei.code:
                    dic = {"uuid":c["lockId"],"code_id":c["keyboardPwdId"],"startDate":c["startDate"],"endDate":c["endDate"],"type":c["keyboardPwdType"],"passcode":c["keyboardPwd"],"ext_id":ext_id}
                    c_list.append(dic)
            logger.info("[{}]: \"Get passcode of lock {}\"".format(self.request.user, lock.uuid))
            return Response(c_list, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})


    @action(detail=False, methods=['post'])
    def add_passcode(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock_uuid = request.POST["uuid"]
            code = request.POST["code"]
            name = request.POST["name"] if "name" in request.POST else ""
            start_date = datetime.strptime(request.POST.get('start_date', ""), "%Y-%m-%d %H:%M")
            end_date = datetime.strptime(request.POST.get('end_date', ""), "%Y-%m-%d %H:%M")
            start_date_gmt = pu.project.gmt_date(start_date)
            end_date_gmt = pu.project.gmt_date(end_date)
            lock = Lock.objects.get(uuid=lock_uuid, project_uuid=pu.project_uuid)
            #err = lock.set_code(code, start_date, end_date, name)
            err = lock.set_code(code, start_date_gmt, end_date_gmt, name)

            if "ext_id" in request.POST:
                ext_id = request.POST["ext_id"]
                lcei, created = LockCodeExtId.objects.get_or_create(project_uuid=pu.project_uuid, lock_uuid=lock.uuid, code=code, ext_id=ext_id)

            if "Error" in str(err):
                logger.error("[{}]: \"{}\"".format(self.request.user, str(err)))
                return Response({"error": True, "msg": str(err)})
            else:
                logger.info("[{}]: \"Added passcode to lock {}\"".format(self.request.user, lock_uuid))
                return Response({"error": False, "code_id": err, "msg": "Code added successfully!"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def change_passcode(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock_uuid = request.POST["uuid"]
            code_id = request.POST["code_id"]
            code = request.POST["code"]
            start_date = datetime.strptime(request.POST.get('start_date', ""), "%Y-%m-%d %H:%M")
            end_date = datetime.strptime(request.POST.get('end_date', ""), "%Y-%m-%d %H:%M")
            start_date_gmt = pu.project.gmt_date(start_date)
            end_date_gmt = pu.project.gmt_date(end_date)
            lock = Lock.objects.get(uuid=lock_uuid, project_uuid=pu.project_uuid)
            #err = lock.change_code(code_id, code, start_date, end_date)
            err = lock.change_code(code_id, code, start_date_gmt, end_date_gmt)
            if "Error" in str(err):
                logger.error("[{}]: \"{}\"".format(self.request.user, str(err)))
                return Response({"error": True, "msg": str(err)})
            else:
                logger.info("[{}]: \"Changed passcode to lock {}\"".format(self.request.user, lock_uuid))
                return Response({"error": False, "msg": "Code changed successfully!"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def remove_passcode(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock_uuid = request.POST["uuid"]
            code_id = request.POST["code_id"]
            lock = Lock.objects.get(uuid=lock_uuid, project_uuid=pu.project_uuid)
            err = lock.remove_code(code_id)
            if "Error" in str(err):
                logger.error("[{}]: \"{}\"".format(self.request.user, str(err)))
                return Response({"error": True, "msg": str(err)})
            else:
                logger.info("[{}]: \"Removed passcode to lock {}\"".format(self.request.user, lock_uuid))
                return Response({"error": False, "msg": "Code removed successfully!"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})


    @action(detail=False, methods=['get'])
    def get_cardcodes(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock = Lock.objects.get(uuid = request.GET["uuid"], project_uuid = pu.project_uuid)
            code_list = lock.get_all_cards()
            c_list = []
            for c in code_list:
                dic = {"uuid":c["lockId"],"code_id":c["cardId"],"startDate":c["startDate"],"endDate":c["endDate"],"cardcode":c["cardNumber"]}
                c_list.append(dic)
            logger.info("[{}]: \"Get card code of lock {}\"".format(self.request.user, lock.uuid))
            return Response(c_list, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def add_cardcode(self, request):
        try:
            #logger.info("[{}]: \"{}\"".format(self.request.user, request.POST))
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock_uuid = request.POST["uuid"]
            code = reverse_cardkey(request.POST["code"])
            start_date = datetime.strptime(request.POST.get('start_date', ""), "%Y-%m-%d %H:%M")
            end_date = datetime.strptime(request.POST.get('end_date', ""), "%Y-%m-%d %H:%M")
            start_date_gmt = pu.project.gmt_date(start_date)
            end_date_gmt = pu.project.gmt_date(end_date)
            #lock = Lock.objects.get(uuid=lock_uuid)
            #lock_list = Lock.objects.filter(uuid=lock_uuid, project_uuid=pu.project_uuid)
            #for l in lock_list:
            #    logger.info("[{}]: \"{} {} {}\"".format(self.request.user, l.uuid, l.alias, l.project_uuid))
            #lock = Lock.objects.filter(uuid=lock_uuid, project_uuid=pu.project_uuid).first()
            lock = Lock.objects.get(uuid=lock_uuid, project_uuid=pu.project_uuid)

            #err = lock.add_card(code, start_date, end_date)
            err = lock.add_card(code, start_date_gmt, end_date_gmt)
            if "Error" in str(err):
                logger.error("[{}]: \"{}\"".format(self.request.user, str(err)))
                return Response({"error": True, "msg": str(err)})
            else:
                logger.info("[{}]: \"Add cardcode to lock {}\"".format(self.request.user, lock_uuid))
                return Response({"error": False, "code_id": err, "msg": "Card added successfully!"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def remove_cardcode(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock_uuid = request.POST["uuid"]
            code_id = request.POST["code_id"]
            lock = Lock.objects.get(uuid=lock_uuid, project_uuid=pu.project_uuid)
            err = lock.remove_card(code_id)
            if "Error" in str(err):
                logger.error("[{}]: \"{}\"".format(self.request.user, str(err)))
                return Response({"error": True, "msg": str(err)})
            else:
                logger.info("[{}]: \"Remove cardcode of lock {}\"".format(self.request.user, lock_uuid))
                return Response({"error": False, "msg": "Card removed successfully!"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def change_period_card(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock_uuid = request.POST["uuid"]
            code_id = request.POST["code_id"]
            start_date = datetime.strptime(request.POST.get('start_date', ""), "%Y-%m-%d %H:%M")
            end_date = datetime.strptime(request.POST.get('end_date', ""), "%Y-%m-%d %H:%M")
            start_date_gmt = pu.project.gmt_date(start_date)
            end_date_gmt = pu.project.gmt_date(end_date)
            lock = Lock.objects.get(uuid=lock_uuid, project_uuid=pu.project_uuid)
            #err = lock.change_period_card(code_id, start_date, end_date)
            err = lock.change_period_card(code_id, start_date_gmt, end_date_gmt)
            if "Error" in str(err):
                logger.error("[{}]: \"{}\"".format(self.request.user, str(err)))
                return Response({"error": True, "msg": str(err)})
            else:
                logger.info("[{}]: \"Change card period of lock {}\"".format(self.request.user, lock_uuid))
                return Response({"error": False, "msg": "Card added successfully!"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def get_records(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock = Lock.objects.get(uuid = request.GET["uuid"], project_uuid=pu.project_uuid)
            code_list = lock.get_all_records()
            c_list = []
            for c in code_list:
                dic = {
                    "uuid": c["lockId"],
                    "type": get_record_type(c["recordType"]),
                    "success": "Yes" if c["success"] == 1 else "No",
                    "username": c["username"],
                    "code": c["keyboardPwd"],
                    "lock_date": timestamp_to_date(c["lockDate"]),
                    "server_date": timestamp_to_date(c["serverDate"])
                }
                c_list.append(dic)
            logger.info("[{}]: \"Get records of lock {}\"".format(self.request.user, lock.uuid))
            return Response(c_list, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def open_lock(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock = Lock.objects.get(uuid = request.GET["uuid"], project_uuid=pu.project_uuid)
            msg = lock.open_lock() 
            if msg == True:
                logger.info("[{}]: \"The lock {} is open\"".format(self.request.user, lock.uuid))
                return Response({"error": 'false', 'msg': 'The lock {} is open'.format(lock.uuid)}, status=status.HTTP_200_OK)
            logger.info("[{}]: \"The lock {} could not be opened\"".format(self.request.user, lock.uuid))
            return Response({"error": 'true', 'msg': 'The lock {} could not be opened'.format(lock.uuid)})
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})

    @extend_schema(
        request=None,
        responses={200: LockTasksResultSerializer, 202: LockTasksAcceptedSerializer},
        parameters=[
            OpenApiParameter('Prefer', str, OpenApiParameter.HEADER, description='Usa respond-async para encolar el trabajo.'),
            OpenApiParameter('Idempotency-Key', UUID, OpenApiParameter.HEADER, description='UUID con guiones, obligatorio con respond-async.'),
        ],
        description="Ejecuta las tareas pendientes de cerraduras del proyecto asociado al token.",
    )
    @action(detail=False, methods=['post'], authentication_classes=[TokenAuthentication])
    def run_tasks(self, request):
        if not request.user.groups.filter(name='api').exists():
            raise PermissionDenied("Se requiere una cuenta de API.")
        try:
            membership = ProjectUser.objects.get(username=request.user.username)
        except (ProjectUser.DoesNotExist, ProjectUser.MultipleObjectsReturned):
            raise PermissionDenied("La cuenta de API debe estar asociada a un único proyecto.")
        if not membership.project_uuid:
            raise PermissionDenied("La cuenta de API debe estar asociada a un proyecto.")
        if request.body:
            raise ValidationError({'detail': 'Envía la petición sin cuerpo. El token identifica el proyecto.'})

        preferences = parse_http_list(request.headers.get('Prefer', ''))
        if any(preference.partition(';')[0].strip().lower() == 'respond-async' for preference in preferences):
            request_id_text = request.headers.get('Idempotency-Key', '').strip()
            try:
                request_id = UUID(request_id_text)
                if str(request_id) != request_id_text.lower():
                    raise ValueError
            except ValueError:
                raise ValidationError({'Idempotency-Key': 'Indica un UUID válido con guiones.'})
            if not Project.objects.filter(uuid=membership.project_uuid).exists():
                raise NotFound("El proyecto asociado a la cuenta de API no existe.")
            accepted_id = queue_lock_tasks(membership.project_uuid, request.user.get_username(), request_id, request_id_text)
            return Response({'request_id': accepted_id}, status=status.HTTP_202_ACCEPTED)

        from connector.cron import locks_tasks_schedule

        report = []
        try:
            summary = locks_tasks_schedule(membership.project_uuid, task_report=report)
        except Project.DoesNotExist:
            raise NotFound("El proyecto asociado a la cuenta de API no existe.")
        logger.info("[%s] Lock tasks for %s: %s", request.user, membership.project_uuid, summary)
        if summary['failed'] and report:
            summary['report'] = format_lock_tasks_report(report)
        return Response(summary)

    @action(detail=False, methods=['post'])
    def refresh_tokens(self, request):
        from django.utils import timezone
        try:
            if not request.user.groups.filter(name='admins').exists():
                logger.info("[{}]: Permission denied!".format(self.request.user))
                return Response( {"error": "true", "msg": "Permission denied"}, status=status.HTTP_403_FORBIDDEN)
    
            now = timezone.now()
            item_list = ProjectLockUser.objects.filter(auto_refresh=True)
            result = []
            failed = []
            for item in item_list:
                expire_date = item.expire_date
                if expire_date is None:
                    continue
                if timezone.is_naive(expire_date) and timezone.is_aware(now):
                    expire_date = timezone.make_aware(expire_date, timezone.get_current_timezone())
                if expire_date > now:
                    continue

                try:
                    item.get_new_token()
                    result.append(item.project.name)
                except Exception as e:
                    # One revoked/invalid TTLock refresh token must not prevent
                    # other projects from refreshing.  Keep enough context in
                    # the log to locate the affected ProjectLockUser while
                    # preserving TTLock's original error message.
                    logger.exception(
                        "[%s]: Unable to refresh TTLock token for "
                        "ProjectLockUser id=%s project_uuid=%s: %s",
                        self.request.user,
                        item.pk,
                        item.project_uuid,
                        e,
                    )
                    failed.append(item.project_uuid)

            logger.info("[{}]: Tokens have been updated!".format(self.request.user))
            return Response(
                {"updated_projects": result, "failed_projects": failed},
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})


class RoomViewSet(RequestIPLoggingMixin, viewsets.ModelViewSet):
    """
    API endpoint that allows users to be viewed or edited.
    """
    queryset = Room.objects.none()
    serializer_class = RoomSerializer
    permission_classes = [IsAuthenticated,]

    def serialize_room(self, item):
        if item != None:
            return Response(RoomSerializer(item, many=False).data)
        return Response({"error": True})

    def get_queryset(self):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
        except (ProjectUser.DoesNotExist, ProjectUser.MultipleObjectsReturned) as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Room.objects.none()
        if not pu.project_uuid:
            return Room.objects.none()
        logger.info("[{}]: \"Room list\"".format(self.request.user))
        return Room.objects.filter(project_uuid=pu.project_uuid)

    @extend_schema(
        request=RoomCreateRequestSerializer,
        responses={200: RoomSerializer, 201: RoomSerializer},
        description="Crea una habitación o devuelve la existente con el mismo número en el proyecto autenticado.",
    )
    def create(self, request):
        try:
            membership = ProjectUser.objects.get(username=request.user.username)
        except (ProjectUser.DoesNotExist, ProjectUser.MultipleObjectsReturned):
            raise PermissionDenied("El usuario debe estar asociado a un proyecto.")
        if not membership.project_uuid:
            raise PermissionDenied("El usuario debe estar asociado a un proyecto.")

        serializer = RoomCreateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        room_data = serializer.validated_data
        with transaction.atomic():
            project = Project.objects.select_for_update().filter(uuid=membership.project_uuid).order_by("pk").first()
            if project is None:
                raise PermissionDenied("El usuario debe estar asociado a un proyecto.")
            room = Room.objects.filter(project_uuid=project.uuid, number=room_data["number"]).first()
            created = room is None
            if created:
                room = Room.objects.create(uuid=new_ui_slug(Room), project_uuid=project.uuid, **room_data)

        return Response(
            self.get_serializer(room).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def retrieve(self, request, pk=None):
        logger.error("[{}]: \"Retrieve function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Retrieve function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def destroy(self, request, pk=None):
        logger.error("[{}]: \"Destroy function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Destroy function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def update(self, request, pk=None):
        logger.error("[{}]: \"Update function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Update function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def partial_update(self, request, pk=None):
        logger.error("[{}]: \"Partial update function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Update function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)


class SensiboViewSet(RequestIPLoggingMixin, viewsets.ViewSet):
    """
    A simple ViewSet for listing or retrieving users.
    """
    serializer_class = EmptySerializer

    def list(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            return Response(pu.project.sensibo_device_list())
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def measurement(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            device_uid = request.GET["device_uid"]
            data_values = pu.project.sensibo_get_measurement(device_uid)
            data_values["error"] = "false"
            return Response(data_values)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def measurement_history(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            device_uid = request.GET["device_uid"]
            data_values = pu.project.sensibo_get_measurement_history(device_uid)
            data_values["error"] = "false"
            return Response(data_values)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def ac_state(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            device_uid = request.GET["device_uid"]
            data_values = pu.project.sensibo_get_ac_state(device_uid)
            data_values["error"] = "false"
            return Response(data_values)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

class TicketViewSet(RequestIPLoggingMixin, viewsets.ViewSet):
    """
    A simple ViewSet for listing or retrieving users.
    """
    serializer_class = EmptySerializer

    @action(detail=False, methods=['POST'])
    def get_tickets(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            #pu = ProjectUser.objects.filter(username=self.request.user.username).first()
            start_date = request.POST["start_date"] if "start_date" in request.POST else ""
            end_date = request.POST["end_date"] if "end_date" in request.POST else ""
            start_id = request.POST["start_id"] if "start_id" in request.POST else ""
            status = request.POST["status"] if "status" in request.POST else "enviado"
            #if start_date != "":
            #    s_date = datetime.strptime(start_date, "%Y-%m-%d_%H:%M")
            #    e_date = datetime.strptime(end_date, "%Y-%m-%d_%H:%M") if end_date != "" else datetime.now()
            form = Form.objects.filter(form_type__code="tpv", form_type__project_uuid=pu.project.uuid).first()
            if form != None:
                return Response(form.to_tickets(start_id, start_date, end_date, status))
            return Response({"error": True, 'msg': 'This project do not have TPV configured!'})
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['POST'])
    def get_tickets2(self, request):
        try:
            logger.info("[DEBUG]: ({}) ENTRANDO EN GET TICKETS2: {}".format(request.META.get('REMOTE_ADDR'), request.POST))
            pu = ProjectUser.objects.get(username=self.request.user.username)
            start_date = request.POST["start_date"] if "start_date" in request.POST else ""
            end_date = request.POST["end_date"] if "end_date" in request.POST else ""

            form = Form.objects.filter(form_type__code="tpv", form_type__project_uuid=pu.project.uuid).first()
            if form != None:
                logger.info("[DEBUG]: PROCESANDO")
                res = form.to_tickets2(start_date, end_date)
                logger.info(f'[DEBUG]: PROCESADO')
                for t in res["tickets"]:
                    logger.info(f'[DEBUG]: TICKET {t["ticket numero"]} {t["fecha"]} {t["hora"]}')
                #logger.info("[DEBUG]: PROCESADO {}".format(res["tickets"]))
                return Response(res)
            return Response({"error": True, 'msg': 'This project do not have TPV configured!'})
        except Exception as e:
            logger.info("[DEBUG]: ERROR {}".format(str(e)))
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': str(e)})

    @action(detail=False, methods=['POST'])
    def get_tickets3(self, request):
        try:
            logger.info("[DEBUG]: ({}) ENTRANDO EN GET TICKETS3: {}".format(request.META.get('REMOTE_ADDR'), request.POST))
            pu = ProjectUser.objects.get(username=self.request.user.username)
            start_date = request.POST["start_date"] if "start_date" in request.POST else ""
            end_date = request.POST["end_date"] if "end_date" in request.POST else ""

            form = Form.objects.filter(form_type__code="tpv", form_type__project_uuid=pu.project.uuid).first()
            if form != None:
                logger.info("[DEBUG]: PROCESANDO")
                res = form.to_tickets3(start_date, end_date)
                #logger.info(f'[DEBUG]: PROCESADO')
                #for t in res["tickets"]:
                #    logger.info(f'[DEBUG]: TICKET {t["ticket numero"]} {t["fecha"]} {t["hora"]}')
                logger.info("[DEBUG]: PROCESADO {}".format(len(res)))
                return Response(res)
            return Response({"error": True, 'msg': 'This project do not have TPV configured!'})
        except Exception as e:
            logger.info("[DEBUG]: ERROR {}".format(str(e)))
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': str(e)})

    @action(detail=False, methods=['POST'])
    def get_tickets_tpv(self, request):
        try:
            if "tpv" not in request.POST:
                return Response({"error": True, 'msg': 'TPV not found in request!'})

            pu = ProjectUser.objects.get(username=self.request.user.username)
            pos = PointOfSale.objects.filter(project_uuid=pu.project.uuid, ext_code=request.POST["tpv"]).first()
            if pos == None:
                return Response({"error": True, 'msg': 'TPV not found!'})

            start_index = request.POST["start_index"] if "start_index" in request.POST else ""
            form = Form.objects.filter(form_type__code="tpv", form_type__project_uuid=pu.project.uuid).first()
            if form == None:
                return Response({"error": True, 'msg': 'This project do not have TPV configured!'})

            return Response(form.to_tickets_pos(pos.uuid, start_index))
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})


class DepositBoxViewSet(RequestIPLoggingMixin, viewsets.ModelViewSet):
    """
    API endpoint that allows users to be viewed or edited.
    """
    queryset = Lock.objects.none()
    serializer_class = LockSerializer
    permission_classes = [IsAuthenticated,]

    def serialize_depositbox(self, item):
        if item != None:
            return Response(LockSerializer(item, many=False).data)
        return Response({"error": True})

    def get_queryset(self):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            logger.info("[{}]: \"Deposit box list\"".format(self.request.user))
            return Lock.objects.filter(project_uuid=pu.project_uuid)
        except:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Lock.objects.none()

    def create(self, request):
        logger.error("[{}]: \"Create function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Create function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def retrieve(self, request, pk=None):
        logger.error("[{}]: \"Retrieve function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Retrieve function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def destroy(self, request, pk=None):
        logger.error("[{}]: \"Destroy function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Destroy function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def update(self, request, pk=None):
        logger.error("[{}]: \"Update function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Update function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def partial_update(self, request, pk=None):
        logger.error("[{}]: \"Partial update function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Update function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    @action(detail=False, methods=['get'])
    def get_passcodes(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock = Lock.objects.get(uuid = request.GET["uuid"], project_uuid = pu.project_uuid)
            code_list = lock.get_all_passcodes()
            c_list = []
            for c in code_list:
                dic = {"uuid":c["lockId"],"code_id":c["keyboardPwdId"],"startDate":c["startDate"],"endDate":c["endDate"],"type":c["keyboardPwdType"],"passcode":c["keyboardPwd"]}
                c_list.append(dic)
            logger.info("[{}]: \"Get passcode of deposit box {}\"".format(self.request.user, lock.uuid))
            return Response(c_list, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})

    @action(detail=False, methods=['get'])
    def get_passcode_by_ext_id(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            ext_id = request.GET["ext_id"]
            lcei = LockCodeExtId.objects.filter(project_uuid=pu.project_uuid, ext_id=ext_id).first()
            if lcei == None:
                logger.error("[{}]: \"External code not found!\"".format(self.request.user))
                return Response({"error": True, "msg": "External code not found!"})
            lock = Lock.objects.get(uuid = lcei.lock_uuid, project_uuid = pu.project_uuid)
            code_list = lock.get_all_passcodes()
            c_list = []
            for c in code_list:
                if c["keyboardPwd"] == lcei.code:
                    dic = {"uuid":c["lockId"],"code_id":c["keyboardPwdId"],"startDate":c["startDate"],"endDate":c["endDate"],"type":c["keyboardPwdType"],"passcode":c["keyboardPwd"],"ext_id":ext_id}
                    c_list.append(dic)
            logger.info("[{}]: \"Get passcode of deposit box {}\"".format(self.request.user, lock.uuid))
            return Response(c_list, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": 'true', 'msg': 'Bad request!'})


    @action(detail=False, methods=['post'])
    def add_passcode(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock_uuid = request.POST["uuid"]
            code = request.POST["code"]
            name = request.POST["name"] if "name" in request.POST else ""
            start_date = datetime.strptime(request.POST.get('start_date', ""), "%Y-%m-%d %H:%M")
            end_date = datetime.strptime(request.POST.get('end_date', ""), "%Y-%m-%d %H:%M")
            start_date_gmt = pu.project.gmt_date(start_date)
            end_date_gmt = pu.project.gmt_date(end_date)
            lock = Lock.objects.get(uuid=lock_uuid, project_uuid=pu.project_uuid)
            #err = lock.set_code(code, start_date, end_date, name)
            err = lock.set_code(code, start_date_gmt, end_date_gmt, name)

            if "ext_id" in request.POST:
                ext_id = request.POST["ext_id"]
                lcei, created = LockCodeExtId.objects.get_or_create(project_uuid=pu.project_uuid, lock_uuid=lock.uuid, code=code, ext_id=ext_id)

            if "Error" in str(err):
                logger.error("[{}]: \"{}\"".format(self.request.user, str(err)))
                return Response({"error": True, "msg": str(err)})
            else:
                logger.info("[{}]: \"Added passcode to deposit box {}\"".format(self.request.user, lock_uuid))
                return Response({"error": False, "code_id": err, "msg": "Code added successfully!"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def change_passcode(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock_uuid = request.POST["uuid"]
            code_id = request.POST["code_id"]
            code = request.POST["code"]
            start_date = datetime.strptime(request.POST.get('start_date', ""), "%Y-%m-%d %H:%M")
            end_date = datetime.strptime(request.POST.get('end_date', ""), "%Y-%m-%d %H:%M")
            start_date_gmt = pu.project.gmt_date(start_date)
            end_date_gmt = pu.project.gmt_date(end_date)
            lock = Lock.objects.get(uuid=lock_uuid, project_uuid=pu.project_uuid)
            #err = lock.change_code(code_id, code, start_date, end_date)
            err = lock.change_code(code_id, code, start_date_gmt, end_date_gmt)
            if "Error" in str(err):
                logger.error("[{}]: \"{}\"".format(self.request.user, str(err)))
                return Response({"error": True, "msg": str(err)})
            else:
                logger.info("[{}]: \"Changed passcode to deposit box {}\"".format(self.request.user, lock_uuid))
                return Response({"error": False, "msg": "Code changed successfully!"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

    @action(detail=False, methods=['post'])
    def remove_passcode(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            lock_uuid = request.POST["uuid"]
            code_id = request.POST["code_id"]
            lock = Lock.objects.get(uuid=lock_uuid, project_uuid=pu.project_uuid)
            err = lock.remove_code(code_id)
            if "Error" in str(err):
                logger.error("[{}]: \"{}\"".format(self.request.user, str(err)))
                return Response({"error": True, "msg": str(err)})
            else:
                logger.info("[{}]: \"Removed passcode to deposit box {}\"".format(self.request.user, lock_uuid))
                return Response({"error": False, "msg": "Code removed successfully!"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})

class GuestCarViewSet(RequestIPLoggingMixin, viewsets.ModelViewSet):
    """
    API endpoint that allows users to be viewed or edited.
    """
    queryset = GuestCar.objects.none()
    serializer_class = GuestCarSerializer
    permission_classes = [IsAuthenticated,]

    def serialize_guestcar(self, item):
        if item != None:
            return Response(GuestCarSerializer(item, many=False).data)
        return Response({"error": True})

    def get_queryset(self):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            logger.info("[{}]: \"Guest car list\"".format(self.request.user))
            return GuestCar.objects.filter(guest__project_id=pu.project_uuid)
        except:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return GuestCar.objects.none()

    @extend_schema(request=GuestCarCreateRequestSerializer, responses={201: GuestCarSerializer})
    def create(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            pcu = ProjectCarUser.objects.filter(project_uuid=pu.project_uuid).first()
            if pcu == None or pcu.code == "":
                msg = "Camera not found!"
                logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                return Response(data={'error': 'true', 'msg': msg}, status=status.HTTP_400_BAD_REQUEST)

            ext_id = request.POST.get('ext_id', "")
            number = request.POST.get('plate', "")
            plate_type_code = request.POST.get('plate_type_code', "")
            guest = Guest.objects.filter(project_id=pu.project_uuid, ext_id=ext_id).first()

            if guest == None:
                msg = "Guest not found!"
                logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                return Response(data={'error': 'true', 'msg': msg}, status=status.HTTP_400_BAD_REQUEST)

            plate_type = None
            if plate_type_code:
                plate_type = PlateType.objects.available_for_project(
                    pu.project_uuid
                ).filter(code=plate_type_code).first()
                if plate_type is None:
                    return Response(
                        data={'error': 'true', 'msg': 'Plate type not found!'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            gc, created = GuestCar.objects.get_or_create(
                number=number,
                guest=guest,
                defaults={'plate_type': plate_type},
            )
            if not created and plate_type_code and gc.plate_type_id != plate_type.id:
                gc.plate_type = plate_type
                gc.save(update_fields=['plate_type'])
            logger.info("[{}]: \"Guest Car {} created for guest {} {}\"".format(self.request.user, number, guest.name, guest.surname))
            gc_data = self.serializer_class(gc).data
            return Response(data=gc_data, status=status.HTTP_201_CREATED)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': "Bad request!"}, status=status.HTTP_400_BAD_REQUEST)

    def retrieve(self, request, pk=None):
        logger.error("[{}]: \"Retrieve function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Retrieve function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def destroy(self, request, pk=None):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            pcu = ProjectCarUser.objects.filter(project_uuid=pu.project_uuid).first()
            if pcu == None or pcu.code == "":
                msg = "Camera not found!"
                logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                return Response(data={'error': 'true', 'msg': msg}, status=status.HTTP_400_BAD_REQUEST)
            number = request.POST.get("plate", "")
            gc = GuestCar.objects.filter(guest__project_id=pu.project_uuid, guest__ext_id=pk, number=number).first()
            if gc != None:
                gc.delete()
            logger.info("[{}]: \"Guest car {} destroyed\"".format(self.request.user, number))
            return Response(data={'error': 'false'}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response(data={'error': 'true', 'msg': 'Bad request!'}, status=status.HTTP_400_BAD_REQUEST)

    def update(self, request, pk=None):
        logger.error("[{}]: \"Update function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Update function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)

    def partial_update(self, request, pk=None):
        logger.error("[{}]: \"Partial update function is not offered in this path.\"".format(self.request.user))
        response = {'message': 'Update function is not offered in this path.'}
        return Response(response, status=status.HTTP_403_FORBIDDEN)


class VehiclePlateViewSet(RequestIPLoggingMixin, viewsets.ModelViewSet):
    """Manage vehicle plates belonging to the authenticated user's project."""
    queryset = VehiclePlate.objects.none()
    serializer_class = VehiclePlateSerializer
    permission_classes = [IsAuthenticated,]
    lookup_field = 'uuid'

    def get_project_uuid(self):
        try:
            return ProjectUser.objects.get(
                username=self.request.user.username
            ).project_uuid
        except ProjectUser.DoesNotExist:
            raise PermissionDenied('The authenticated user has no project assigned.')

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['project_uuid'] = self.get_project_uuid()
        return context

    def get_queryset(self):
        project_uuid = self.get_project_uuid()
        logger.info("[{}]: \"Vehicle plate list\"".format(self.request.user))
        return VehiclePlate.objects.filter(
            project_id=project_uuid
        ).select_related("plate_type")

    def perform_create(self, serializer):
        serializer.save(project_id=self.get_project_uuid())

    def destroy(self, request, *args, **kwargs):
        vehicle_plate = self.get_object()
        plate = vehicle_plate.plate
        vehicle_plate.delete()
        logger.info(
            '[{}]: "Vehicle plate {} deleted"'.format(request.user, plate)
        )
        return Response(
            {
                'success': True,
                'message': 'Matrícula eliminada correctamente.',
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=False, methods=['GET'], url_path='plate-types')
    def plate_types(self, request):
        # Keep this endpoint scoped to accounts with a project, just like the
        # plate CRUD endpoints, even though types themselves are global.
        self.get_project_uuid()
        plate_types = PlateType.objects.available_for_project(
            self.get_project_uuid()
        )
        return Response(PlateTypeSerializer(plate_types, many=True).data)

    @action(detail=False, methods=['GET'], url_path='access-plates')
    def access_plates(self, request):
        """Return project plates and plates belonging to guests currently staying."""
        project_uuid = self.get_project_uuid()
        now = timezone.now()
        guest_cars = GuestCar.objects.filter(
            guest__project_id=project_uuid,
            guest__check_in__lte=now,
            guest__check_out__gte=now,
        ).select_related('guest', 'plate_type')

        return Response({
            'vehicle_plates': VehiclePlateSerializer(
                self.get_queryset(), many=True, context=self.get_serializer_context()
            ).data,
            'guest_cars': GuestCarSerializer(guest_cars, many=True).data,
        })


class AccessZoneViewSet(RequestIPLoggingMixin, viewsets.ViewSet):
    """
    A simple ViewSet for access zones.
    """
    serializer_class = EmptySerializer

    @action(detail=False, methods=['POST'])
    def get_access(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)
            start_date = request.POST["start_date"] if "start_date" in request.POST else ""
            end_date = request.POST["end_date"] if "end_date" in request.POST else ""
            access_zone = request.POST["access_zone"] if "access_zone" in request.POST else ""
            band_code = request.POST["band_code"] if "band_code" in request.POST else ""

            if start_date == "":
                date = datetime.today() + timedelta(days=-7)
                start_date = date.strftime("%Y-%m-%d")
            if end_date == "":
                date = datetime.today() + timedelta(days=7) 
                end_date = date.strftime("%Y-%m-%d")
            start_date = f"{start_date} 00:00:00"
            end_date = f"{end_date} 23:59:59"
            kwargs = {"access_point__zone__project_uuid": pu.project.uuid, "date__range": (start_date, end_date)}
            if access_zone != "":
                kwargs["access_point__zone__uuid"] = access_zone
            if band_code != "":
                kwargs["wristband__code"] = reverse_cardkey(band_code)

            access_list = WristbandAccess.objects.filter(**kwargs)
            return Response(WristbandAccessSerializer(access_list, many=True).data, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})


    @action(detail=False, methods=['POST'])
    def access_check(self, request):
        try:
            pu = ProjectUser.objects.get(username=self.request.user.username)

            access_point = request.POST["access_point"] if "access_point" in request.POST else ""
            code = request.POST["band_code"] if "band_code" in request.POST else ""

            ap = get_or_none(WristbandAccessPoint, access_point, "uuid")
            if ap== None:
                msg = "Punto de acceso no encontrado!"
                logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                return Response({"error": True, 'msg': msg})

            band = Wristband.get_active_by_project(pu.project, reverse_cardkey(code))
            if band == None:
                msg = "Pulsera no encontrada!"
                logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                return Response({"error": True, 'msg': msg})

            if not band.can_access_zone(ap.zone):
                msg = "Este usuario no tiene permisos para acceder a esta zona!" 
                logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                return Response({"error": True, 'msg': msg})

            last_access = band.access.all().order_by("-id").first()
            if last_access == None:
                #Primer acceso
                if not ap.in_point:
                    msg = "Este es un punto de salida y no se ha registrado ninguna entrada!"
                    logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                    return Response({"error": True, 'msg': msg})
                else:
                    msg = "Ha entrado correctamente!"
                    WristbandAccess.objects.create(wristband=band, access_point=ap, inside=True)
                    logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                    return Response({"error": False, 'msg': msg})

            else:
                #Esta fuera
                if not last_access.inside:
                    #Punto de salida
                    if not ap.in_point:
                        msg = "Este es un punto de salida y no se ha registrado ninguna entrada"
                        logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                        return Response({"error": True, 'msg': msg})
                    #Punto de entrada
                    else:
                        msg = "Ha entrado correctamente!"
                        WristbandAccess.objects.create(wristband=band, access_point=ap, inside=True)
                        logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                        return Response({"error": False, 'msg': msg})
                #Esta dentro
                else:
                    #Punto de salida
                    if not ap.in_point:
                        msg = "Ha salido correctamente!"
                        WristbandAccess.objects.create(wristband=band, access_point=ap, inside=False)
                        logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                        return Response({"error": False, 'msg': msg})
                    #Punto de entrada
                    else:
                        msg = "Este es un punto de entrada y no se ha registrado ninguna salida"
                        logger.error("[{}]: \"{}\"".format(self.request.user, msg))
                        return Response({"error": True, 'msg': msg})
            return Response({"error": True, 'msg': 'Error!'})
        except Exception as e:
            logger.error("[{}]: \"{}\"".format(self.request.user, str(e)))
            return Response({"error": True, 'msg': 'Bad request!'})
