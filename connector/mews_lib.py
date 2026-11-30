from django.template.loader import render_to_string
from django.conf import settings
from django.utils.translation import gettext as _
from datetime import datetime, timedelta, timezone
from dateutil.relativedelta import relativedelta
from connector.models import ProjectMewsUser
from web.models import Room, Project
from guest.models import Guest, KeyCode
from padword.commons import new_ui_slug
from padword.email_lib import send_email

import requests
import hashlib
import urllib
import json
import random
import string
import os

try:
    API_URL = settings.MEWS_API_URL
    CLIENT_ID = settings.MEWS_CLIENT_ID
except:
    API_URL = "https://api.mews.com/api/connector/v1/"
    CLIENT_ID = "Padword"

BOOKINGS_URL = "reservations/getAll/2023-06-06"
CUSTOMERS_URL = "customers/getAll"
RESOURCES_URL = "resources/getAll"
CONFIRM_STATE = ProjectMewsUser.CONFIRMED_STATE
STARTED_STATE = ProjectMewsUser.STARTED_STATE
CANCELED_STATE = "Canceled"

def get_param(dic, key):
    return dic[key] if key in dic else ""

def get_reservation_date(dic, actual_key, scheduled_key):
    """Return an actual reservation date only when MEWS has populated it.

    MEWS can return its epoch sentinel (1970-01-01) for an actual date that
    has not been set yet.  Such a value must not replace the scheduled stay
    dates used to create the guest reservation.
    """
    actual_date = get_param(dic, actual_key)
    if actual_date:
        try:
            if datetime.strptime(actual_date, "%Y-%m-%dT%H:%M:%SZ").year > 1970:
                return actual_date
        except (TypeError, ValueError):
            pass
    return get_param(dic, scheduled_key)

def get_timestamp(value):
    try:
        return int(round(value.timestamp() * 1000))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None

def write_log(result):
    f = open(os.path.join(settings.BASE_DIR, "mews.log"), "a", encoding='utf-8')
    f.write("{}\n".format(result))
    f.close()

class MewsAPIError(Exception):
    def __init__(self, menssage='Invalid Parameter'):
        self.menssage=menssage

    def __str__(self):
        return 'Error: {}'.format(self.menssage)

class Mews():
    def __init__(
        self, client_token, access_token, *,
        start_time=ProjectMewsUser.DEFAULT_IMPORT_START_TIME,
        end_time=ProjectMewsUser.DEFAULT_IMPORT_END_TIME,
        end_day_offset=0,
    ):
        self.client_token = client_token
        self.access_token = access_token
        today = datetime.now(timezone.utc).date()
        self.ini_date = datetime.combine(today, start_time, tzinfo=timezone.utc)
        self.end_date = datetime.combine(today + timedelta(days=end_day_offset), end_time, tzinfo=timezone.utc)
    
    def __send_request__(self, _url_request, _params=""):
        try:
            _headers = {}
            _headers['Accept'] = 'application/json'
            if _params != "":
                _response = requests.get(_url_request, headers=_headers, params=_params)
            else:
                _response = requests.get(_url_request, headers=_headers)
            _response.raise_for_status()
            return _response
        except requests.exceptions.HTTPError as errh:
            raise MewsAPIError(menssage=errh)
        except requests.exceptions.ConnectionError as errc:
            raise MewsAPIError(menssage=errc)
        except requests.exceptions.Timeout as errt:
            raise MewsAPIError(menssage=errt)
        except requests.exceptions.RequestException as err:
            raise MewsAPIError(menssage=err)

    def __send_post_request__(self, _url_request, _json):
        try:
            _headers = {}
            _headers['Accept'] = 'application/json'
            _response = requests.post(_url_request, headers=_headers, json=_json)
            _response.raise_for_status()
            return _response
        except requests.exceptions.HTTPError as errh:
            raise MewsAPIError(menssage=errh)
        except requests.exceptions.ConnectionError as errc:
            raise MewsAPIError(menssage=errc)
        except requests.exceptions.Timeout as errt:
            raise MewsAPIError(menssage=errt)
        except requests.exceptions.RequestException as err:
            raise MewsAPIError(menssage=err)

    def get_bookings(self, state=STARTED_STATE):
        if self.end_date <= self.ini_date:
            raise MewsAPIError(_("El fin del intervalo de importación debe ser posterior al inicio."))

        try:
            url = f"{API_URL}{BOOKINGS_URL}"
            params = {
                "ClientToken": "{}".format(self.client_token),
                "AccessToken": "{}".format(self.access_token),
                "Client": CLIENT_ID,
                "States": [state],
            }
            reservations = []
            start = self.ini_date
            while start < self.end_date:
                # Mews limits ScheduledStartUtc to three months per request.
                end = min(start + relativedelta(months=3), self.end_date)
                interval = {
                    "StartUtc": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "EndUtc": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                limitation = {"Count": 1000}
                while True:
                    page = self.__send_post_request__(url, {
                        **params,
                        "ScheduledStartUtc": interval,
                        "Limitation": limitation,
                    }).json()
                    items = page["Reservations"]
                    reservations.extend(items)
                    cursor = page.get("Cursor")
                    if len(items) < limitation["Count"] or not cursor:
                        break
                    if cursor == limitation.get("Cursor"):
                        raise ValueError("Mews returned a repeated reservations cursor")
                    limitation = {"Count": limitation["Count"], "Cursor": cursor}
                start = end
            return reservations
        except Exception as err:
            raise MewsAPIError(menssage=err)

    def get_customer(self, customer_id):
        try:
            _url_request = "{}{}".format(API_URL, CUSTOMERS_URL)
            params = {
                    "ClientToken": "{}".format(self.client_token),
                    "AccessToken": "{}".format(self.access_token),
                    "Client": "Padword",
                    "CustomerIds": [customer_id]
            }
            dic = self.__send_post_request__(_url_request, params).json()
            items = dic["Customers"]
            return items
        except Exception as err:
            raise MewsAPIError(menssage=err)

    def get_resource(self, resource_id):
        try:
            _url_request = "{}{}".format(API_URL, RESOURCES_URL)
            params = {
                    "ClientToken": "{}".format(self.client_token),
                    "AccessToken": "{}".format(self.access_token),
                    "Client": "Padword",
                    "ResourceIds": [resource_id]
            }
            dic = self.__send_post_request__(_url_request, params).json()
            items = dic["Resources"]
            return items
        except Exception as err:
            raise MewsAPIError(menssage=err)

    def get_resources(self):
        try:
            _url_request = "{}{}".format(API_URL, RESOURCES_URL)
            params = {
                    "ClientToken": "{}".format(self.client_token),
                    "AccessToken": "{}".format(self.access_token),
                    "Client": "Padword",
            }
            dic = self.__send_post_request__(_url_request, params).json()
            items = dic["Resources"]
            return items
        except Exception as err:
            raise MewsAPIError(menssage=err)


class MewsBooking():
    def __init__(self, dic):
        self.id = get_param(dic, "Id")
        self.service_id = get_param(dic, "ServiceId")
        self.account_id = get_param(dic, "AccountId")
        self.booker_id = get_param(dic, "BookerId")
        self.start = get_reservation_date(dic, "ActualStartUtc", "ScheduledStartUtc")
        self.end = get_reservation_date(dic, "ActualEndUtc", "ScheduledEndUtc")
        self.create_date = get_param(dic, "CreatedUtc")
        self.update_date = get_param(dic, "UpdatedUtc")
        self.number = get_param(dic, "Number")
        self.state = get_param(dic, "State")
        self.resource_id = get_param(dic, "AssignedResourceId")
        self.customer = None
        self.room = None
        self.created = False

class MewsCustomer():
    def __init__(self, dic):
        self.id = get_param(dic, "Id")
        self.name = "{} {}".format(get_param(dic, "FirstName"), get_param(dic, "LastName"))
        self.phone = get_param(dic, "Phone")
        self.email = get_param(dic, "Email")
        self.language = get_param(dic, "LanguageCode")

class MewsResource():
    def __init__(self, dic):
        self.id = get_param(dic, "Id")
        self.number = get_param(dic, "Name")
        self.state = get_param(dic, "State")

'''
    FUNCTIONS
'''
def get_ext_id(booking):
    return "{}__{}".format(booking.id, booking.number)

def get_date(date):
    return datetime.strptime("{}".format(date), "%Y-%m-%dT%H:%M:%SZ")

def get_code(project):
    code = ""
    kc = 1
    while kc > 0:
        code = ''.join([random.choice(string.digits) for i in range(4)]) 
        kc = KeyCode.objects.filter(guest__project_id=project.uuid, code=code).count()
    return code

def room_exist(project_uuid, room):
    count = Room.objects.filter(project_uuid=project_uuid, number=room).count()
    return (count > 0)

def send_email_code(guest, code, pmu):
    from django.utils import translation

    try:
        subject = _("Códigos de acceso")
        body = ""
        project = guest.project
        check_in = project.local_date(guest.check_in)
        check_out = project.local_date(guest.check_out)
        with translation.override(guest.language.lower()):
            body = render_to_string("mews/email_template.html", {
                'guest': guest,
                'project': project,
                'code': code,
                'pmu': pmu,
                'check_in': check_in,
                'check_out': check_out,
            })
        #write_log(f"---- CORREO - Checkin: {guest.check_in} - Checkout: {guest.check_out} - Guest: {guest.id}")
        send_email(subject, "", settings.EMAIL_FROM_DEFAULT, [guest.email], body)
    except Exception as e:
        print(e)
    return body

def create_booking(pmu, booking, av):
    project = Project.objects.filter(uuid=pmu.project_uuid).first()
    checkin = project.local_date(get_date(booking.start))
    checkout = project.local_date(get_date(booking.end))
    #checkin = get_date(booking.start)
    #checkout = get_date(booking.end)
    room = booking.room
    required_room_state = pmu.room_state
    err = ""

    write_log("---- CREANDO RESERVA MEWS")
    write_log(f"ID: {booking.id} - Número:{booking.number} - Checkin:{checkin} - Checkout:{checkout}")

    if (
        room is not None
        and (not required_room_state or room.state == required_room_state)
        and room_exist(pmu.project_uuid, room.number)
    ):
        write_log(f"--Reserva con habitación {room.number} en estado {room.state!r}")
        ext_id = get_ext_id(booking)
        guest = Guest.objects.filter(ext_id=ext_id, project_id=pmu.project_uuid, deleted=0).first()
        if guest == None:
            write_log("--Reserva CREADA")
            guest = Guest(UUID = new_ui_slug(Guest, "UUID"), ext_id=ext_id, project_id=pmu.project_uuid)
            booking.created = True
        
        if booking.customer != None:
            guest.name = booking.customer.name
            guest.mobile = booking.customer.phone if booking.customer.phone != None else ""
            guest.email = booking.customer.email if booking.customer.email != None else ""
            guest.language = booking.customer.language.split("-")[0] if booking.customer.language != None else ""
        
        # Store the project's wall-clock time while keeping datetime objects
        # for the lock-code creation that happens immediately after save().
        guest.check_in = checkin.replace(tzinfo=None)
        guest.check_out = checkout.replace(tzinfo=None)
        guest.room = room.number
        guest.save()

        if booking.created:
            lock_code = get_code(project)

            #lock_checkin = guest.check_in_gmt
            #lock_checkout = guest.check_out_gmt
            #write_log(
            #    "-- CÓDIGO CERRADURA MEWS: "
            #    f"Guest:{guest.id} "
            #    f"Checkin:{guest.check_in!r} ({type(guest.check_in).__name__}) "
            #    f"Checkout:{guest.check_out!r} ({type(guest.check_out).__name__}) "
            #    f"CheckinGMT:{lock_checkin!r} "
            #    f"CheckoutGMT:{lock_checkout!r} "
            #    f"CheckinTimestamp:{get_timestamp(lock_checkin)} "
            #    f"CheckoutTimestamp:{get_timestamp(lock_checkout)}"
            #)
            err = guest.add_all_key_code(lock_code)
            write_log(f"-- RESULTADO CÓDIGO CERRADURA MEWS: Guest:{guest.id} Error:{err!r}")
            if guest.email != "" and pmu.send_email:
                #write_log(f"--Enviando correo. Checkin: {guest.check_in} - Checkout: {guest.check_out}")
                send_email_code(guest, lock_code, pmu)
    return booking, err

def delete_booking(pwu, booking):
    ext_id = get_ext_id(booking)
    guest = Guest.objects.filter(ext_id=ext_id, project_id=pwu.project_uuid, deleted=0).first()
    if guest != None:
        guest.delete()

def create_room(pmu, room, i):
    r = Room.objects.filter(project_uuid=pmu.project_uuid, number=room.number).first()
    if r == None:
        r = Room.objects.create(project_uuid=pmu.project_uuid, number=room.number, alias=room.number, order=i, uuid=new_ui_slug(Room))

def get_booking_list(pmu):
    av = Mews(
        pmu.client_token, pmu.access_token,
        start_time=pmu.import_start_time,
        end_time=pmu.import_end_time,
        end_day_offset=pmu.import_end_day_offset,
    )
    result = av.get_bookings(state=pmu.booking_state)
    #print(result)
    booking_list = []
    i = 0
    write_log("--- GET BOOKING LIST")
    for item in result:
        #print("--1--")
        print(item)
        write_log("------------------------------------------------------")
        write_log("SIGUIENTE RESERVA:")
        write_log(item)
        i += 1
        node = MewsBooking(item)

        customers = av.get_customer(node.account_id)
        for customer in customers:
            node_c = MewsCustomer(customer)
            node.customer = node_c
            break

        if (node.resource_id != None):
            rooms = av.get_resource(node.resource_id)
            for room in rooms:
                node_r = MewsResource(room)
                node.room = node_r
                break

        node, err = create_booking(pmu, node, av)
        booking_list.append(node)
    #print("Total: {}".format(i))
    return booking_list

def cancel_booking_list(pmu):
    av = Mews(pmu.client_token, pmu.access_token)
    result = av.get_bookings(CANCELED_STATE)
    #print(result)
    booking_list = []
    i = 0
    for item in result:
        i += 1
        node = MewsBooking(item)
        booking_list.append(node)
        delete_booking(pmu, node)
    return booking_list

def get_room_list(pmu):
    av = Mews(pmu.client_token, pmu.access_token)
    result = av.get_resources()
    room_list = []
    i = 0
    for item in result:
        #print(item)
        room = MewsResource(item)
        room_list.append(room)
        create_room(pmu, room, i)
        i += 1
    return room_list
