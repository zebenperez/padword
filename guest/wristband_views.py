from django.conf import settings
from django.http import HttpResponse
from django.db import transaction
from django.views.decorators.http import require_POST
from django.contrib import auth
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils.translation import ugettext_lazy as _ 

from .models import Guest, KeyCard
from .wristband_models import Wristband, WristbandBalance, WristbandType, WristbandLog, WristbandBackup, WristbandBackupBalance
from .wristband_models import WristbandAccess, WristbandAccessPoint, WristbandAccessZone, WristbandAccessZoneGuest
from web.models import Project, Waiter
from padword.commons import show_exc, get_or_none, get_param, reverse_cardkey, get_float, get_int, update_cron
from padword.commons import get_session, set_session, get_date_ini, get_date_end
from padword.decorators import group_required, require_cron_updates_enabled
from bookings.models import Form, TotemPayment
from bookings.common_lib import user_in_group
from connector.models import ProjectStripeUser
from connector.libstripe import ShStripe
from padword.email_lib import send_email

from datetime import datetime
import csv

import logging
logger = logging.getLogger(__name__)


'''
    Bands in guest
'''
@group_required("admins", "projects")
def guest_band_details(request):
    try:
        guest = get_or_none(Guest, get_param(request.GET, "obj_id"))
        #print(guest)
        return render(request, "guest/bands/guest-details-bands.html", {"obj": guest})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_add(request):
    try:
        guest = get_or_none(Guest, get_param(request.GET, "obj_id"))
        return render(request, "guest/bands/guest-details-bands-form.html", {"obj": guest, "step": 0})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_save(request):
    try:
        guest = get_or_none(Guest, get_param(request.GET, "obj_id"))
        code = reverse_cardkey(get_param(request.GET, "value"))

        b = Wristband.objects.filter(code=code).first()
        #for b in b_list:
        #    if b != None and b.guest.have_valid_booking():
        if b != None:
            #msg = "There are another user ({} {} - {}) with this band!".format(b.guest.name, b.guest.surname, b.guest.room)
            err = "True"
            return render(request, "guest/bands/guest-details-bands-form.html", {"obj": guest, "band": b, "step": 0, "err": err})
        
        type_list = WristbandType.objects.all()
        band = Wristband.objects.create(guest=guest, code=code)
        return render(request, "guest/bands/guest-details-bands-form.html", {"obj": guest, "band": band, "type_list": type_list, "step": 1})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_name(request):
    try:
        guest = get_or_none(Guest, get_param(request.GET, "obj_id"))
        band = get_or_none(Wristband, get_param(request.GET, "band_id"))
        band.name = get_param(request.GET, "value")
        band.save()
        type_list = WristbandType.objects.all()
        return render(request, "guest/bands/guest-details-bands-form.html", {"obj": guest, "band": band, "type_list": type_list, "step": 2})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_type(request):
    try:
        guest = get_or_none(Guest, get_param(request.GET, "obj_id"))
        band = get_or_none(Wristband, get_param(request.GET, "band_id"))
        band.type = get_or_none(WristbandType, get_param(request.GET, "value"))
        band.save()
        type_list = WristbandType.objects.all()
        return render(request, "guest/bands/guest-details-bands-form.html", {"obj": guest, "band": band, "type_list": type_list, "step": 3})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_locks(request):
    try:
        band = get_or_none(Wristband, get_param(request.GET, "obj_id"))
        if "locks" in request.GET and request.GET["locks"] == "true":
            band.guest.add_all_key_card(band.code, band.name)
            band.locks = True
            band.save()
        type_list = WristbandType.objects.all()
        return render(request, "guest/bands/guest-details-bands-form.html", {"obj": band.guest, "band": band, "type_list": type_list, "step": 4})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_kid(request):
    try:
        band = get_or_none(Wristband, get_param(request.GET, "obj_id"))
        band.kid = True if "kid" in request.GET and request.GET["kid"] == "true" else False
        band.save()
        type_list = WristbandType.objects.all()
        return render(request, "guest/bands/guest-details-bands-form.html", {"obj": band.guest, "band": band, "type_list": type_list, "step": 5})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_balance_add(request):
    try:
        band = get_or_none(Wristband, get_param(request.GET, "obj_id"))
        amount = get_float(get_param(request.GET, "balance"))
        if amount > 0:
            balance = WristbandBalance.objects.create(wristband=band, amount=amount, desc=_("Init charge"))
        set_default_zones(band)
        return render(request, "guest/guest-details-tabs.html", {'obj':band.guest, 'current_tab':'bands', 'temp_range':range(16,26)})
        #return render(request, "guest/bands/guest-details-bands-list.html", {"obj": band.guest})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_edit(request):
    try:
        band = get_or_none(Wristband, get_param(request.GET, "obj_id"))
        type_list = WristbandType.objects.all()
        return render(request, "guest/bands/guest-details-bands-edit-form.html", {"obj": band, "type_list": type_list})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_remove(request):
    try:
        band = get_or_none(Wristband, get_param(request.GET, "obj_id"))
        guest = band.guest 
        code = band.code
        band.delete()
        if request.GET["band_lock"] == "true":
            guest.remove_all_key_cards(code)
        return render(request, "guest/bands/guest-details-bands-list.html", {"obj": guest})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_remove2(request):
    try:
        guest = get_or_none(Guest, get_param(request.GET, "guest"))
        band = get_or_none(Wristband, get_param(request.GET, "obj_id"))
        band_guest = band.guest 
        code = band.code
        band.delete()
        if request.GET["band_lock"] == "true":
            band_guest.remove_all_key_cards(code)
        return render(request, "guest/bands/guest-details-bands-form.html", {"obj": guest, "step": 0})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})


@require_POST
@group_required("admins")
def guest_band_paytef_release(request):
    """Release a Totem payment only after an administrator reconciles Paytef."""
    band = get_or_none(Wristband, request.POST.get('band_id', ''))
    payment_id = request.POST.get('payment_id', '')
    confirmed = request.POST.get('confirmed', '') == 'true'
    if band is None or band.guest is None:
        return HttpResponse(_('Pulsera no encontrada.'), status=404)

    message = ''
    try:
        with transaction.atomic():
            payment = TotemPayment.objects.select_for_update().filter(
                pk=payment_id,
                band_id=band.id,
                project_uuid=band.guest.project_id,
            ).first()
            if payment is None:
                message = _('No se ha encontrado el intento de pago de esta pulsera.')
            elif payment.status not in (TotemPayment.STATUS_UNKNOWN, TotemPayment.STATUS_PROCESSING):
                message = _('Este pago ya está resuelto y no se puede liberar desde aquí.')
            elif not confirmed:
                message = _('Debe confirmar que ha comprobado Paytef antes de liberar el reintento.')
            else:
                note = 'Liberado manualmente por {} tras conciliación en Paytef.'.format(request.user.username)
                payment.status = TotemPayment.STATUS_FAILED
                payment.active_key = None
                payment.error_message = '{}\n{}'.format(payment.error_message, note).strip()
                payment.save(update_fields=['status', 'active_key', 'error_message', 'updated_at'])
                logger.warning('[paytef] Manual release reference=%s band_id=%s user=%s', payment.reference, band.id, request.user.username)
                message = _('Reintento liberado. Puede volver a cobrar la pulsera desde el tótem.')
    except Exception as e:
        logger.exception('[paytef] Could not manually release payment band_id=%s payment_id=%s', band.id, payment_id)
        message = _('No se ha podido liberar el reintento: {}').format(str(e))

    return render(request, 'guest/bands/guest-details-bands-list.html', {'obj': band.guest, 'msg': message})


@group_required("admins", "projects")
def guest_bands_balance(request):
    try:
        guest = get_or_none(Guest, get_param(request.GET, "obj_id"))
        return render(request, "guest/bands/bands.html", {"obj": guest})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_balance_list(request):
    try:
        band = get_or_none(Wristband, get_param(request.GET, "obj_id"))
        return render(request, "guest/bands/balance.html", {"band": band})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_balance_form(request):
    try:
        band = get_or_none(Wristband, get_param(request.GET, "obj_id"))
        balance = get_or_none(WristbandBalance, get_param(request.GET, "balance_id"))
        if balance == None:
            balance = WristbandBalance.objects.create(wristband=band)
        return render(request, "guest/bands/balance-form.html", {"obj": balance})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_balance_remove(request):
    try:
        balance = get_or_none(WristbandBalance, get_param(request.GET, "obj_id"))
        band = balance.wristband
        balance.delete()
        return render(request, "guest/bands/balance.html", {"band": band})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_balance_print(request, obj_id):
    try:
        band = get_or_none(Wristband, obj_id)
        return render(request, "guest/bands/balance-print.html", {"obj": band, "err": False})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})


def manage_zone(guest, zone, band, add):
    if add == "True":
        WristbandAccessZoneGuest.objects.get_or_create(guest=guest, zone=zone, code=band.code)
    else:
        obj = WristbandAccessZoneGuest.objects.filter(guest=guest, zone=zone, code=band.code).first()
        if obj != None:
            obj.delete()
 
@group_required("admins", "projects")
def guest_band_manage_zone(request):
    try:
        guest = get_or_none(Guest, get_param(request.GET, "obj_id"))
        zone = get_or_none(WristbandAccessZone, get_param(request.GET, "zone"))
        add = get_param(request.GET, "add")
        #temp = get_param(request.GET, "temp")
        card = get_param(request.GET, "card")
        if card != "":
            band = get_or_none(KeyCard, get_param(request.GET, "band"))
        else:
            band = get_or_none(Wristband, get_param(request.GET, "band"))

        manage_zone(guest, zone, band, add)
        access_zones = WristbandAccessZone.objects.filter(project_uuid=guest.project_id)
        context = {"obj": guest, "band": band, "card": card, "access_zones": access_zones}
        return render(request, "guest/guest-access-points.html", context)

        #template = "guest/guest-access-points.html" if temp != "" else "guest/bands/access-points.html"
        #return render(request, template, {"obj": guest, "band": band, "card": card, "access_zones": access_zones})
        #return render(request, "guest/bands/access-points.html", {"obj": guest, "band": band})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_band_manage_all_zone(request):
    try:
        guest = get_or_none(Guest, get_param(request.GET, "obj_id"))
        add = get_param(request.GET, "add")
        #temp = get_param(request.GET, "temp")
        card = get_param(request.GET, "card")
        if card != "":
            band = get_or_none(KeyCard, get_param(request.GET, "band"))
        else:
            band = get_or_none(Wristband, get_param(request.GET, "band"))
        access_zones = WristbandAccessZone.objects.filter(project_uuid=guest.project_id)

        #for zone in guest.access_zones():
        for zone in access_zones:
            manage_zone(guest, zone, band, add)
        context = {"obj": guest, "band": band, "card": card, "access_zones": access_zones}
        return render(request, "guest/guest-access-points.html", context)

        #template = "guest/guest-access-points.html" if temp != "" else "guest/bands/access-points.html"
        #return render(request, template, {"obj": guest, "band": band, "card": card, "access_zones": access_zones})
        #return render(request, "guest/bands/access-points.html", {"obj": guest, "band": band})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

def set_default_zones(band):
    access_zones = WristbandAccessZone.objects.filter(project_uuid=band.guest.project_id, default=True)
    for zone in access_zones:
        WristbandAccessZoneGuest.objects.get_or_create(guest=band.guest, zone=zone, code=band.code)

'''
    Wristbands
'''
@group_required("admins")
def wristbands(request):
    return render (request, "wristbands/wristbands.html", {'active': 'searchbands'})

@group_required("admins")
def wristbands_search(request):
    value = reverse_cardkey(get_param(request.GET, "value"))
    band_result = Wristband.objects.filter(code=value)
    return render (request, "wristbands/wristbands-search.html", {'band_list': band_result, 'band_code': value})

'''
    Wristbands by project
'''
@group_required("projects")
def wristbands_by_project(request):
    try:
        return render (request, "wristbands-by-project/wristbands.html", {'active': 'searchbands'})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def wristbands_search_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        value = reverse_cardkey(get_param(request.GET, "value"))
        band_result = Wristband.objects.filter(code=value, guest__project_id=project.uuid)
        return render (request, "wristbands-by-project/wristbands-search.html", {'band_list': band_result, 'band_code': value})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def wristbands_backup_search_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        value = reverse_cardkey(get_param(request.GET, "value"))
        band_result = WristbandBackup.objects.filter(code=value, project_uuid=project.uuid)
        return render (request, "wristbands-by-project/wristbands-backup-search.html", {'band_list': band_result, 'band_code': value})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def wristbands_backup_balance(request):
    try:
        wb = get_or_none(WristbandBackup, get_param(request.GET, "obj_id"))
        return render (request, "wristbands-by-project/wristbands-backup-balance.html", {'band': wb})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

'''
    Wristbands Access
'''
def access_search(request):
    project = request.session["s_access_project"] if "s_access_project" in request.session else ""
    band = request.session["s_access_band"] if "s_access_band" in request.session else ""
    ini_date = request.session["s_access_ini_date"] if "s_access_ini_date" in request.session else ""
    end_date = request.session["s_access_end_date"] if "s_access_end_date" in request.session else ""

    kwargs = {}
    if project != "":
        kwargs["access_point__zone__project_uuid"] = project
    if band != "" and band != 0:
        kwargs["wristband__code"] = band
    if ini_date != "":
        i_date = datetime.strptime(ini_date, "%Y-%m-%d").replace(hour=0, minute=0)
        kwargs["date__gte"] = i_date
    if end_date != "":
        e_date = datetime.strptime(end_date, "%Y-%m-%d").replace(hour=23, minute=59)
        kwargs["date__lte"] = e_date
    access_list = WristbandAccess.objects.filter(**kwargs)
    return access_list 

@group_required("admins")
def wristbands_access(request):
    request.session["s_access_ini_date"] = datetime.now().strftime("%Y-%m-%d")
    request.session["s_access_end_date"] = datetime.now().strftime("%Y-%m-%d")
    project_list = Project.objects.filter(active=1).order_by('name')
    context = {'active': 'wristbands-access', 'item_list': access_search(request), 'project_list': project_list}
    return render(request, "wristbands/access/wristbands.html", context)

@group_required("admins")
def wristbands_access_search(request):
    request.session["s_access_project"] = get_param(request.GET, "project")
    request.session["s_access_band"] = reverse_cardkey(get_param(request.GET, "band"))
    request.session["s_access_ini_date"] = get_param(request.GET, "ini_date")
    request.session["s_access_end_date"] = get_param(request.GET, "end_date")
    return render (request, "wristbands/access/wristbands-list.html", {'item_list': access_search(request),})
    #band = Wristband.objects.filter(code=value).first()
    #return render (request, "wristbands/access/wristbands-search.html", {'band': band_result, 'band_code': value})

def wristbands_access_index(request, project_uuid, point_uuid):
    try:
        project = get_or_none(Project, project_uuid, "uuid")
        ap = get_or_none(WristbandAccessPoint, point_uuid, "uuid")

        #if not ap.is_open():
        #    msg = _("Esta zona se encuentra cerrada!")
        #    return render(request, "wristbands/access/result.html", {'error':True, 'msg': msg})

        return render(request, "wristbands/access/index.html", {'project': project, 'access_point': ap})
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})

def wristbands_access_check(last_access, ap, band):
    if not band.can_access_zone(ap.zone):
        msg = _("Error!, No tiene permisos para acceder a esta zona")
        return True, msg

    if last_access == None:
        #Primer acceso
        if not ap.in_point:
            msg = _("Error!, Este es un punto de salida y no se ha registrado ninguna entrada")
            return True, msg
        else:
            msg = _('Ha entrado correctamente!')
            WristbandAccess.objects.create(wristband=band, access_point=ap, inside=True)
            return False, msg
    else:
        #Esta fuera
        if not last_access.inside:
            #Punto de salida
            if not ap.in_point:
                msg = _("Error!, Este es un punto de salida y no se ha registrado ninguna entrada")
                return True, msg
            #Punto de entrada
            else:
                msg = _('Ha entrado correctamente!')
                WristbandAccess.objects.create(wristband=band, access_point=ap, inside=True)
                return False, msg
        #Esta dentro
        else:
            #Punto de salida
            if not ap.in_point:
                msg = _('Ha salido correctamente!')
                WristbandAccess.objects.create(wristband=band, access_point=ap, inside=False)
                return False, msg
            #Punto de entrada
            else:
                msg = _("Error!, Este es un punto de entrada y no se ha registrado ninguna salida")
                return True, msg

def wristbands_access_send(request):
    try:
        project_uuid = get_param(request.GET, "obj_id")
        point_uuid = get_param(request.GET, "point")
        project = get_or_none(Project, project_uuid, "uuid")
        ap = get_or_none(WristbandAccessPoint, point_uuid, "uuid")
        code = get_param(request.GET, "value")

        if "lg" in request.GET:
            code = reverse_cardkey(code)
            
        if ap == None:
            msg = _("Error!, No se encuentra el punto de acceso")
            return render(request, "wristbands/access/result.html", {'error':True, 'msg': msg})

        band = Wristband.get_active_by_project(project, code)
        if band == None:
            msg = _("Error!, Por favor revise que:<br/>- La pulsera está dada de alta<br/>- Las fechas de uso son correctas")
            return render(request, "wristbands/access/result.html", {'error':True, 'msg': msg})
            
        last_access = band.access.all().order_by("-id").first()
        err, msg = wristbands_access_check(last_access, ap, band)
        return render(request, "wristbands/access/result.html", {'error': err, 'msg': msg})
    except Exception as e:
        print(e)
        return render(request, "wristbands/pay-result.html", {'error':True, 'msg': e})
        #return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def wristbands_access_export_csv(request):
    try:
        access_list = access_search(request)
        response = HttpResponse(
            content_type='text/csv',
            headers={'Content-Disposition': 'attachment; filename="access.csv"'},
        )

        writer = csv.writer(response)
        writer.writerow(['Fecha', 'Pulsera', 'Huésped', 'Zona', 'Entrada/Salida'])
        for item in access_list:
            inside = "Entrada" if item.inside else "Salida"
            code = item.wristband.code if item.wristband != None else ""
            guest = item.wristband.guest.name if item.wristband != None and item.wristband.guest != None else ""
            zone = item.access_point.zone.name if item.access_point != None and item.access_point.zone != None else ""
            writer.writerow([item.date, code, guest, zone, inside])
        return response
    except Exception as e:
        return HttpResponse("Error: {}".format(e))

@require_cron_updates_enabled
@group_required("admins", "projects")
def wristbands_access_schedule(request):
    try:
        zone = get_or_none(WristbandAccessZone, get_param(request.GET, "obj_id"))
        time = get_param(request.GET, "time")

        zone.reset_time = time
        zone.save()

        function = "wristband_access_schedule"
        
        hour = time.split(":")[0] if time != "-1" else time
        minute = time.split(":")[1] if time != "-1" else time
        update_cron(hour.lstrip("0"), minute.lstrip("0"), function, zone.id)
        return HttpResponse("Saved!")
    except Exception as e:
        print (show_exc(e))
        return HttpResponse("Error!")

'''
    Wristbands Access Admin Local
'''
@group_required("projects")
def wristbands_access2(request):
    try:
        project = get_or_none(Project, request.project_id)
        request.session["s_access_project"] = project.uuid
        request.session["s_access_ini_date"] = datetime.now().strftime("%Y-%m-%d")
        request.session["s_access_end_date"] = datetime.now().strftime("%Y-%m-%d")
        context = {'active':'wristbands-access', 'item_list':access_search(request)}
        return render(request, "wristbands-by-project/access/wristbands.html", context)
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def wristbands_access_search2(request):
    try:
        project = get_or_none(Project, request.project_id)
        request.session["s_access_project"] = project.uuid
        request.session["s_access_band"] = reverse_cardkey(get_param(request.GET, "band"))
        request.session["s_access_ini_date"] = get_param(request.GET, "ini_date")
        request.session["s_access_end_date"] = get_param(request.GET, "end_date")
        return render (request, "wristbands-by-project/access/wristbands-list.html", {'item_list': access_search(request),})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


'''
    Wristbands Direct Pay
'''
def check_user(user):
    if not user.is_authenticated:
        return False
    if not user_in_group(user, "waiters"):
        return False
    return True

def pay_access(request, project_uuid):
    project = get_or_none(Project, project_uuid, "uuid")

    context = {'project_uuid': project.uuid}
    if check_user(request.user):
        next_url = reverse("wristband-pay-index", kwargs = context)
    else:
        auth.logout(request)
        next_url = reverse("wristband-pay-login-form")

    form = Form.objects.filter(form_type__code="wb-pay", form_type__project_uuid=project.uuid).first()
    context["next_url"] = next_url
    context["cat"] = form.get_category
    return render(request, 'wristbands/pay-welcome.html', context)

def pay_login_form(request):
    return render(request, "wristbands/pay-form-login.html", {'project_uuid': request.GET["project_uuid"], 'error': ''})

def pay_login(request):
    '''
        Guest access by form
    '''
    try:
        project_uuid = request.POST["project_uuid"]
        username = request.POST["username"]
        password = request.POST["password"]

        if username == "" or password == "":
            err = _('You must to complete username and password!')
            return render(request, "wristbands/pay-form-login.html", {'project_uuid': project_uuid, 'error': err})

        project = get_or_none(Project, project_uuid, "uuid")

        user = auth.authenticate(request, username=username, password=password)
        if user is None:
            err = _('Username or password incorrect!')
            return render(request, "wristbands/pay-form-login.html", {'project_uuid': project_uuid, 'error': err})

        waiter = Waiter.objects.filter(username = username, project_uuid = project.uuid).first()
        if waiter == None:
            err = _('Waiter not found!')
            return render(request, "wristbands/pay-form-login.html", {'project_uuid': project_uuid, 'error': err})

        auth.login(request, user)

        return redirect(reverse("wristband-pay-index", kwargs = {'project_uuid': project_uuid}))
    except Exception as e:
        logger.error("[pay-login] {}".format(str(e)))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("waiters")
def pay_index(request, project_uuid):
    try:
        project = get_or_none(Project, project_uuid, "uuid")

        return render(request, "wristbands/pay-index.html", {'project': project})
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("waiters")
def pay_send(request):
    try:
        project_uuid = get_param(request.GET, "obj_id")
        project = get_or_none(Project, project_uuid, "uuid")
        code = get_param(request.GET, "value")
        amount = get_float(get_param(request.GET, "amount"))
        amount = get_int(round(amount, 2) * 100)

        if "lg" in request.GET:
            code = reverse_cardkey(code)
            
        if amount == 0:
            return render(request, "wristbands/pay-result.html", {'error':True, 'msg': _('Error: No ha introducido un importe!')})
            #return HttpResponse(_('Error: No ha introducido un importe!'))

        band = Wristband.get_active_by_project(project, code)
        if band == None:
            msg = _("Error!, Por favor revise que:<br/>- La pulsera está dada de alta<br/>- Las fechas de uso son correctas")
            return render(request, "wristbands/pay-result.html", {'error':True, 'msg': msg})
            #return render(request, "wristbands/pay-result.html", {'error':True, 'msg': _('Error: Pulsera no encontrada!')})
            
        #guest = band.guest
        #if not guest.have_valid_booking():
        #    return render(request, "wristbands/pay-result.html", {'error':True, 'msg': _('Error: El huésped no tiene una reserva válida!')})

        #if guest.project_id != project_uuid:
        #    return render(request, "wristbands/pay-result.html", {'error':True, 'msg': _('Error: La pulsera no es válida!')})

        guest = band.guest
        psu = ProjectStripeUser.objects.filter(project_uuid=guest.project_id).first()
        if psu is None:
            return render(request, "wristbands/pay-result.html", {'error':True, 'msg': _('No se ha encontrado la Api Key!')})
            #return HttpResponse(_('No se ha encontrado la Api Key!'))

        guest_name = "{} {}".format(guest.name, guest.surname)
        gs = guest.stripe
        gc = guest.card

        st = ShStripe(psu.api_key)
        obj_id, next_action = st.create_stripe_payment_intent(gs.stripe_id, gs.payment_method, amount, "eur")
        if obj_id == "" or obj_id == None:
            return render(request, "wristbands/pay-result.html", {'error':True, 'msg': _('Error procesando el pago!')})
            #return HttpResponse(_('Error procesando el pago!'))

        add_log_to_band(guest_name, amount, band)

        try:
            pay_send_email(amount, guest.email)
        except Exception as e:
            print(e)

        #msg = _('El pago se ha añadido correctamente al huésped: {}!'.format(guest_name))
        #return render(request, "wristbands/pay-result.html", {'error':False, 'msg': msg, 'next_action': next_action})
        form = Form.objects.filter(form_type__code="wb-pay", form_type__project_uuid=project.uuid).first()
        return render(request, "wristbands/pay-result-success.html", {'desc': form.desc, 'date': datetime.now(), 'guest': guest_name, 'band': band.name, 'amount': amount, 'next_action': next_action})
    except Exception as e:
        print(e)
        return render(request, "wristbands/pay-result.html", {'error':True, 'msg': e})
        #return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("waiters")
def pay_close(request):
    auth.logout(request)
    project_uuid = request.GET["project_uuid"] if "project_uuid" in request.GET else ""
    return redirect(reverse("wristband-pay-access", kwargs = {'project_uuid': project_uuid}))

@group_required("waiters")
def pay_confirm(request):
    #project_uuid = request.GET["project_uuid"] if "project_uuid" in request.GET else ""
    return render(request, "wristbands/pay-confirm.html", {})

def add_log_to_band(guest_name, amount, band):
    try:
        str_amount = "{:.2f}".format(float(amount)/100)
    except:
        str_amount = "---"
    desc = _("Pago directo con tarjeta del huésped {} por un importe de {} euros".format(guest_name, str_amount))
    WristbandLog.objects.create(desc=desc, wristband=band)

def pay_send_email(amount, email):
    subject = "Pago con tarjeta {}".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    body = "Ha realizado un pago con tarjeta por un importe de {} euros".format(amount) 
    send_email(subject, body, settings.EMAIL_FROM_DEFAULT, [email])


'''
    Wristbands close
'''
def remove_wristband_backup_balance(wbb):
    for item in wbb.balances.all():
        item.delete()

def create_wristband_backup_balance(wb, wbb):
    for item in wb.balances.all():
        WristbandBackupBalance.objects.create(date=item.date, amount=item.amount, desc=item.desc, wristband=wbb)

def get_or_update_wristband_backup(wb):
    #wbb = get_or_none(WristbandBackup, wb.code, "code")
    wbb = WristbandBackup.objects.filter(code=wb.code, guest_uuid=wb.guest.UUID).first()
    if wbb == None:
        wbb = WristbandBackup.objects.create(code=wb.code, guest_uuid=wb.guest.UUID)
    else:
        remove_wristband_backup_balance(wbb)
    wbb.kid = wb.kid
    wbb.locks = wb.locks
    wbb.name = wb.name
    wbb.project_uuid = wb.guest.project_id
    #wbb.guest_uuid = wb.guest.UUID
    wbb.guest_name = "{} {}".format(wb.guest.name, wb.guest.surname)
    wbb.guest_mobile = wb.guest.mobile
    wbb.guest_email = wb.guest.email
    wbb.guest_room = wb.guest.room
    wbb.check_in = wb.guest.check_in
    wbb.check_out = wb.guest.check_out
    if wb.type != None:
        wbb.type = wb.type.name
    wbb.save()
    create_wristband_backup_balance(wb, wbb)
    return wbb

@group_required("projects")
def wristbands_close(request):
    try:
        wb = get_or_none(Wristband, get_param(request.GET, "obj_id"))
        if wb.balance != 0:
            return render(request, "guest/bands/wristbands-close.html", {"band": wb,"err": True})
        obj = get_or_update_wristband_backup(wb)
        return render(request, "guest/bands/wristbands-close.html", {"obj": obj, "band": wb, "err": False})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def wristbands_close_balance(request):
    try:
        wb = get_or_none(Wristband, get_param(request.POST, "obj_id"))
        cash = get_param(request.POST, "cash")
        desc = get_param(request.POST, "desc")
        bal = float(wb.balance)
        if bal < 0:
            txt = _("Pago realizado ")
        else:
            txt = _("Devolución realizada ")
        if cash == "0":
            txt += _("en efectivo. ")
        else:
            txt += _("con tarjera. ")
        txt += _("Observaciones: {}".format(desc))
        balance = WristbandBalance.objects.create(wristband=wb, amount=bal*-1, desc=txt)
        #balance = WristbandBalance.objects.create(wristband=wb, amount=bal*-1, desc=desc)
        obj = get_or_update_wristband_backup(wb)
        return render(request, "guest/bands/wristbands-close-main.html", {"obj": obj, "err": False})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def wristbands_close_print(request, obj_id):
    try:
        wb = get_or_none(Wristband, obj_id)
        wbb = WristbandBackup.objects.filter(code=wb.code).first()
        return render(request, "guest/bands/wristbands-close-balances.html", {"obj": wbb, "err": False})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def wristbands_log(request):
    import os

    f = open(os.path.join(settings.BASE_DIR, "wristbands.log"), "r", encoding='utf-8')
    text = f.read()
    try:
        log_list = [f for f in os.listdir(settings.LOGPATH) if re.match(r'.*wristbands.*', f)]
    except:
        log_list = []
    return render(request, 'cron-log.html', {'text': text.replace("\n", "<br/>"), 'log_list': log_list})

'''
    DAILY CLOSE
'''
def guest_wristbands_daily_items(request):
    date = get_session(request, "s_wb_daily_date", "")
    if date == "":
        date = datetime.today().strftime("%Y-%m-%d")
    item_list = WristbandBackup.objects.filter(date__range=(get_date_ini(date), get_date_end(date)))
    return item_list

@group_required("projects")
def daily_close(request):
    try:
        project = get_or_none(Project, request.project_id)
        item_list = guest_wristbands_daily_items(request)
        context = {'item_list': item_list, "project_uuid": project.uuid}
        return render (request, "wristbands/wristband-daily-close.html", context)
    except Exception as e:
        print (show_exc(e))
        #logger.error("[bookings-orders_by_project] {}".format(str(e)))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def daily_close_search(request):
    try:
        project = get_or_none(Project, request.project_id)
        set_session(request, "s_wb_daily_date", get_param(request.GET, "value"))
        item_list = guest_wristbands_daily_items(request)
        context = {'item_list': item_list, "project_uuid": project.uuid}
        return render (request, "wristbands/wristband-daily-close-content.html", context)
    except Exception as e:
        print (show_exc(e))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def daily_close_csv(request):
    try:
        access_list = access_search(request)
        response = HttpResponse(
            content_type='text/csv',
            headers={'Content-Disposition': 'attachment; filename="bands_daily.csv"'},
        )

        item_list = guest_wristbands_daily_items(request)
        writer = csv.writer(response)
        writer.writerow(['Habitación', 'Huésped', 'Fecha de inicio', 'Fecha de fin', 'Nombre', 'Tipo', 'Niños', 'Balance'])
        for item in item_list:
            writer.writerow([item.guest_room,item.guest_name,item.check_in,item.check_out,item.name,item.type,item.kid,item.balance])
        return response
    except Exception as e:
        return HttpResponse("Error: {}".format(e))


