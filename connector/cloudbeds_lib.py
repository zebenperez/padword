from django.conf import settings
from django.db.models import Q
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from web.models import Room
from guest.models import Guest
from padword.commons import new_ui_slug
from .cloudbeds_auth import (
    APP_STATE_EVENT, RESERVATION_EVENTS, WEBHOOK_HEADER, normalize_property_id, property_token, webhook_secret,
)

import requests
import hashlib
import urllib
import json
import random
import string
import time
import os

try:
    API_URL = settings.CLOUDBEDS_API_URL
except:
    API_URL = "https://api.cloudbeds.com/api/v1.2/"

BOOKINGS_URL = "getReservations"
BOOKING_URL = "getReservation"
ROOMS_URL = "getRooms"
GUEST_URL = "getGuest"
BOOKING_PUT_URL = "putReservation"
WEBHOOK_URL = "postWebhook"
WEBHOOK_LIST_URL = "getWebhooks"
WEBHOOK_DELETE_URL = "deleteWebhook"
CUSTOM_FIELD_URL = "postCustomField"
CONFIRM_STATE = "confirmed"
WEBHOOK_PATH = '/connector/cloudbeds/webhook/'
END_POINT_URL = settings.MAIN_URL.rstrip('/') + WEBHOOK_PATH
WEBHOOK_EVENTS = RESERVATION_EVENTS | {APP_STATE_EVENT}

def get_param(dic, key):
    return dic[key] if key in dic else ""

class CloudbedsAPIError(Exception):
    def __init__(self, menssage='Invalid Parameter'):
        self.menssage=menssage

    def __str__(self):
        return 'Error: {}'.format(self.menssage)

class Cloudbeds():
    def __init__(self, token):
        self.token = token
        self.ids = ""
        self.send_codes = False
        #self.codes = ""
        #self.links = ""
    
    def __send_request__(self, _url_request, _params=""):
        try:
            _headers = {}
            _headers['Accept'] = 'application/json'
            _headers['x-api-key'] = '{}'.format(self.token)
            if _params != "":
                _response = requests.get(_url_request, headers=_headers, params=_params, timeout=15)
            else:
                _response = requests.get(_url_request, headers=_headers, timeout=15)
            _response.raise_for_status()
            return _response
        except requests.exceptions.HTTPError as errh:
            raise CloudbedsAPIError(menssage=errh)
        except requests.exceptions.ConnectionError as errc:
            raise CloudbedsAPIError(menssage=errc)
        except requests.exceptions.Timeout as errt:
            raise CloudbedsAPIError(menssage=errt)
        except requests.exceptions.RequestException as err:
            raise CloudbedsAPIError(menssage=err)

    def __send_post_request__(self, _url_request, _json):
        try:
            _headers = {}
            _headers['Accept'] = 'application/json'
            _headers['x-api-key'] = '{}'.format(self.token)
            _response = requests.post(_url_request, headers=_headers, data=_json, timeout=15, allow_redirects=False)
            #_response = requests.post(_url_request, headers=_headers, json=_json)
            _response.raise_for_status()
            return _response
        except requests.exceptions.HTTPError as errh:
            raise CloudbedsAPIError(menssage=errh)
        except requests.exceptions.ConnectionError as errc:
            raise CloudbedsAPIError(menssage=errc)
        except requests.exceptions.Timeout as errt:
            raise CloudbedsAPIError(menssage=errt)
        except requests.exceptions.RequestException as err:
            raise CloudbedsAPIError(menssage=err)

    def __send_put_request__(self, _url_request, _json):
        try:
            _headers = {}
            #_headers['Accept'] = 'application/json'
            #_headers['x-api-key'] = '{}'.format(self.token)
            _headers['Authorization'] = 'Bearer {}'.format(self.token)
            _headers['Content-Type'] = 'application/x-www-form-urlencoded'
            _response = requests.put(_url_request, headers=_headers, data=_json, timeout=15)
            _response.raise_for_status()
            return _response
        except requests.exceptions.HTTPError as errh:
            raise CloudbedsAPIError(menssage=errh)
        except requests.exceptions.ConnectionError as errc:
            raise CloudbedsAPIError(menssage=errc)
        except requests.exceptions.Timeout as errt:
            raise CloudbedsAPIError(menssage=errt)
        except requests.exceptions.RequestException as err:
            raise CloudbedsAPIError(menssage=err)

    def __send_delete_request__(self, _url_request, _params=""):
        try:
            _headers = {}
            _headers['Accept'] = 'application/json'
            _headers['x-api-key'] = '{}'.format(self.token)
            if _params != "":
                _response = requests.delete(_url_request, headers=_headers, params=_params, timeout=15)
            else:
                _response = requests.delete(_url_request, headers=_headers, timeout=15)
            _response.raise_for_status()
            return _response
        except requests.exceptions.HTTPError as errh:
            raise CloudbedsAPIError(menssage=errh)
        except requests.exceptions.ConnectionError as errc:
            raise CloudbedsAPIError(menssage=errc)
        except requests.exceptions.Timeout as errt:
            raise CloudbedsAPIError(menssage=errt)
        except requests.exceptions.RequestException as err:
            raise CloudbedsAPIError(menssage=err)


    def get_bookings(self, checkin, checkout, status=CONFIRM_STATE, *, property_id=None):
        try:
            _url_request = "{}{}".format(API_URL, BOOKINGS_URL)
            params = {
                "checkInFrom": checkin,
                "checkInTo": checkout,
                "includeAllRooms": "true",
                "status": "confirmed"
            }
            if property_id:
                params['propertyID'] = property_id
            dic = self.__send_request__(_url_request, params).json()
            items = dic["data"]
            return items
        except Exception as err:
            raise CloudbedsAPIError(menssage=err)

    def get_booking(self, booking_id, property_id=None):
        try:
            _url_request = "{}{}".format(API_URL, BOOKING_URL)
            params = {'reservationID': booking_id}
            if property_id:
                params['propertyID'] = property_id
            dic = self.__send_request__(_url_request, params).json()
            items = dic["data"]
            return items
        except Exception as err:
            raise CloudbedsAPIError(menssage=err)

    def get_rooms(self, property_id):
        try:
            _url_request = "{}{}?propertyIDs={}&pageNumber=1&pageSize=500".format(API_URL, ROOMS_URL, property_id)
            dic = self.__send_request__(_url_request, {}).json()
            items = dic["data"][0]["rooms"]
            return items
        except Exception as err:
            raise CloudbedsAPIError(menssage=err)

    def get_guest(self, guest_id):
        try:
            _url_request = "{}{}".format(API_URL, GUEST_URL)
            dic = self.__send_request__(_url_request, {"guestID":guest_id}).json()
            items = dic["data"]
            return items
        except Exception as err:
            raise CloudbedsAPIError(menssage=err)

    def set_booking_code(self, booking_id, param, code):
        try:
            _url_request = "{}{}".format(API_URL, BOOKING_PUT_URL)
            params = {
                'reservationID': booking_id,
                'customFields[0][customFieldName]': param,
                'customFields[0][customFieldValue]': code
            }
            dic = self.__send_put_request__(_url_request, params).json()
            #print(dic)
            items = dic["data"]
            return items
        except Exception as err:
            raise CloudbedsAPIError(menssage=err)

    def get_webhook(self, property_id):
        try:
            _url_request = "{}{}".format(API_URL, WEBHOOK_LIST_URL)
            params = { "propertyID": property_id }
            dic = self.__send_request__(_url_request, params).json()
            return dic
        except Exception as err:
            raise CloudbedsAPIError(menssage=err)

    def set_webhook(self, obj, action, property_id, secret):
        if urlsplit(END_POINT_URL).scheme != 'https' or urlsplit(API_URL).scheme != 'https':
            raise CloudbedsAPIError('Webhook registration requires HTTPS')
        try:
            _url_request = "{}{}".format(API_URL, WEBHOOK_URL)
            params = {
                "endpointUrl": END_POINT_URL,
                "object": obj,
                "action": action,
                "propertyID": property_id,
                "authHeaderName": WEBHOOK_HEADER,
                "authHeaderValue": property_token(secret, property_id),
            }
            dic = self.__send_post_request__(_url_request, params).json()
            return dic
        except Exception as err:
            raise CloudbedsAPIError(menssage=err)

    def delete_webhook(self, property_id, subs_id):
        try:
            _url_request = "{}{}".format(API_URL, WEBHOOK_DELETE_URL)
            params = { "propertyID": property_id, "subscriptionID": subs_id }
            dic = self.__send_delete_request__(_url_request, params).json()
            return dic
        except Exception as err:
            raise CloudbedsAPIError(menssage=err)

    def set_custom_field(self, name):
        try:
            _url_request = "{}{}".format(API_URL, CUSTOM_FIELD_URL)
            params = {
                "name": name,
                "shortcode": name,
                "maxCharacters": 2000,
                "isPersonal": "False"
            }
            dic = self.__send_post_request__(_url_request, params).json()
            return dic
        except Exception as err:
            raise CloudbedsAPIError(menssage=err)


class CloudbedsBooking():
    def __init__(self, dic):
        self.id = get_param(dic, "reservationID")
        self.property_id = get_param(dic, "propertyID")
        self.source_id = get_param(dic, "sourceID")
        self.source_name = get_param(dic, "sourceName")
        self.guest_id = get_param(dic, "guestID")
        self.guest_name = get_param(dic, "guestName")
        self.reservation_start = get_param(dic, "startDate")
        self.reservation_end = get_param(dic, "endDate")
        self.start = self.reservation_start
        self.end = self.reservation_end
        self.assigned = get_param(dic, "assigned") or []
        self.created = get_param(dic, "dateCreated")
        self.updated = get_param(dic, "dateModified")
        self.status = get_param(dic, "status")
        self.adults = get_param(dic, "adults")
        self.children = get_param(dic, "children")
        self.balance = get_param(dic, "balance")
        #self.customer = None
        self.rooms = []
        self.created = False
        self.trace = ""
        self.plate, self.plate2 = self.get_plates(dic)

    @staticmethod
    def get_plates(dic):
        """Return vehicle plates from a Cloudbeds custom-fields node."""
        plate = ""
        plate2 = ""
        for custom_field in get_param(dic, "customFields") or []:
            field_name = (custom_field.get("customFieldName") or "").strip().casefold()
            if field_name == "matricula":
                plate = custom_field.get("customFieldValue", "")
            elif field_name == "matricula extra":
                plate2 = custom_field.get("customFieldValue", "")
        return plate, plate2

    def get_subreservation_dates(self, sub_id):
        for assignment in self.assigned:
            if get_param(assignment, "subReservationID") == sub_id:
                return (
                    get_param(assignment, "startDate"),
                    get_param(assignment, "endDate"),
                )
        return self.reservation_start, self.reservation_end

class CloudbedsBookingRoom():
    def __init__(self, dic):
        self.id = get_param(dic, "roomID")
        self.check_in = get_param(dic, "roomCheckIn")
        self.check_out = get_param(dic, "roomCheckOut")
        self.status = get_param(dic, "roomStatus")
        self.name = get_param(dic, "roomName")
        self.subreservation_id = get_param(dic, "subReservationID")
        self.type_id = get_param(dic, "roomTypeID")
        self.type_name = get_param(dic, "roomTypeName")
        self.guest_id = get_param(dic, "guestID")
        self.guest_name = get_param(dic, "guestName")
        self.adults = get_param(dic, "adults")
        self.children = get_param(dic, "children")

class CloudbedsGuest():
    def __init__(self, dic):
        self.id = get_param(dic, "guestID")
        self.first_name = get_param(dic, "firstName")
        self.last_name = get_param(dic, "lastName")
        self.email = get_param(dic, "email")
        self.phone = get_param(dic, "phone")
        self.cell_phone = get_param(dic, "cellPhone")
        self.country = get_param(dic, "country")
        self.plate, self.plate2 = CloudbedsBooking.get_plates(dic)

class CloudbedsGuest2():
    def __init__(self, dic):
        self.id = get_param(dic, "guestID")
        self.first_name = get_param(dic, "guestFirstName")
        self.last_name = get_param(dic, "guestLastName")
        self.email = get_param(dic, "guestEmail")
        self.phone = get_param(dic, "guestPhone")
        self.cell_phone = get_param(dic, "guestCellPhone")
        self.country = get_param(dic, "guestCountry")
        self.plate, self.plate2 = CloudbedsBooking.get_plates(dic)

class CloudbedsRoom():
    def __init__(self, dic):
        self.id = get_param(dic, "roomID")
        self.name = get_param(dic, "roomName")
        self.description = get_param(dic, "roomDescription")
        self.max_guests = get_param(dic, "maxGuests")
        self.is_private = get_param(dic, "isPrivate")
        self.is_virtual = get_param(dic, "isVirtual")
        self.room_blocked = get_param(dic, "roomBlocked")
        self.type_id = get_param(dic, "roomTypeID")
        self.type_name = get_param(dic, "roomTypeName")
        self.type_name_short = get_param(dic, "roomTypeNameShort")

class CloudbedsRoom2():
    def __init__(self, dic):
        self.id = get_param(dic, "roomID")
        self.name = get_param(dic, "roomName")
        self.type_name = get_param(dic, "roomTypeName")
        self.subreservation_id = get_param(dic, "subReservationID")
        self.check_in = ""
        self.check_out = ""


'''
    FUNCTIONS
'''
def get_ext_id(booking, guest, room):
    return "{}".format(room.subreservation_id)

def get_code(pcu, mobile=""):
    return mobile.rstrip()[-4:] if pcu.code_mobile and mobile != "" else ''.join([random.choice(string.digits) for i in range(4)]) 

def get_date(date, hour, minute):
    return datetime.strptime("{} {}:{}".format(date, hour, minute), "%Y-%m-%d %H:%M")

def get_depth(msg):
    if "[7]" in msg:
        return "Reserva creada correctamente y códigos enviados" if not "Error" in msg else "Reserva creada correctamente"
    elif "[6.2]" in msg:
        return "Reserva modificada correctamente"
    elif "[6.1]" in msg:
        return "No se han podido crear los códigos"
    elif "[5]" in msg:
        return "La reserva no es nueva ni hay cambios"
    elif "[4]" in msg:
        return "El evento NO es 'reservation/created' o no hay reserva (no se puede modificar)"
    elif "[3]" in msg:
        return "No hay list de habitacione en la reserva"
    elif "[2]" in msg:
        return "No hay lista de huéspedes en la reserva"
    elif "[1]" in msg:
        return "El estado de la reserva no se reconoce"
    else:
        return ""

def room_exist(project_uuid, room):
    count = Room.objects.filter(project_uuid=project_uuid, number=room).count()
    return (count > 0)

def send_lock_code(pcu, guest, booking_id):
    lock_code = get_code(pcu, guest.mobile)
    err = guest.add_all_key_code(lock_code)
    av = Cloudbeds(pcu.token)
    av.set_booking_code(booking_id, "lockCode", lock_code)
    av.set_booking_code(booking_id, "lockLink", guest.pwa_link)

def create_booking(pcu, room, booking, bguest, av, ev=""):
    checkin = get_date(booking.start, pcu.ini_time.hour, pcu.ini_time.minute)
    checkout = get_date(booking.end, pcu.end_time.hour, pcu.end_time.minute)
    today = datetime.today().replace(hour=0, minute=0, second=0, microsecond=0)
    e_date = today + timedelta(pcu.days)
    r = room.id if room != None else "-1"
    room_ex = room_exist(pcu.project_uuid, r)
    err = ""
    msg = ""
    #msg += "\n Habitación: {} ({}) - {}".format(r, room_ex, booking.status)
    #msg += "\n Fechas: {} {} {}".format(checkin, e_date, today)

    if room_ex and (booking.status == "confirmed" or booking.status == "checked_in") and checkin <= e_date and checkin >= today:
        #msg += "\n Entrando"
        ext_id = get_ext_id(booking, bguest, room)
        msg += f"\n [4] Ext_id: {ext_id}"
        guest = Guest.objects.filter(ext_id=ext_id, project_id=pcu.project_uuid, deleted=0).first()
        msg += f"\n [4] Guest: {guest}"
        if guest != None or ev == "reservation/created":
            if guest == None:
                guest = Guest(UUID = new_ui_slug(Guest, "UUID"), ext_id=ext_id, project_id=pcu.project_uuid)
                booking.created = True
            
            gc_in = guest.check_in.strftime("%Y-%m-%d %H:%M:%S")
            gc_out = guest.check_out.strftime("%Y-%m-%d %H:%M:%S")
            c_in = checkin.strftime("%Y-%m-%d %H:%M:%S")
            c_out = checkout.strftime("%Y-%m-%d %H:%M:%S")
            change_booking = True if gc_in != c_in or gc_out != c_out or guest.room != r else False
            #msg += "\n Checkin {} == {}".format(gc_in, c_in)
            #msg += "\n Checkout {} == {}".format(gc_out, c_out)
            #msg += "\n Checkout {} == {}".format(guest.room, r)
            #msg += "\n Change Booking {}".format(change_booking)
            #print(bguest)
            #print(bguest.first_name)
            guest.name = bguest.first_name
            guest.surname = bguest.last_name
            guest.mobile = bguest.cell_phone
            guest.email = bguest.email
            guest.language = bguest.country
            
            guest.check_in = checkin
            guest.check_out = checkout
            guest.room = r
            guest.save()
            msg += f"\n [5] Asignando: {guest.room} ({guest.name}) {booking.created} {change_booking}"

            # Cloudbeds can place these custom fields on either the booking
            # or the guest. Prefer the guest value because it belongs to the
            # guest being created or updated.
            plate = bguest.plate or booking.plate
            plate2 = bguest.plate2 or booking.plate2
            msg += f"\n [5.1] Matrículas: {plate} {plate2}"
            guest.sync_cloudbeds_plates(plate, plate2)

            if booking.created:
                msg += "\n [6.1] CREADA: {}".format(guest.ext_id)
                lock_code = get_code(pcu, guest.mobile)
                #msg += "-- CODE: {} - mobile {} - code mobile{}".format(lock_code, guest.mobile, pcu.code_mobile)
                #print(lock_code)
                if guest.lock_code == "":
                    err = guest.add_all_key_code(lock_code)
                    msg += "\n [7] CODES: {}".format(err)
                av.send_codes = True
            elif change_booking:
                #time.sleep(3)
                msg += "\n [6.2] MODIFICADA: {}".format(guest.ext_id)
                err = guest.change_room(r)
                msg += "\n [6.2] CHANGE ROOM: {}".format(err)
                av.send_codes = True
    return msg

def create_room(pcu, room, index):
    r = Room.objects.filter(project_uuid=pcu.project_uuid, number=room.id).first()
    if r != None:
        return r

    r =  Room.objects.create(project_uuid=pcu.project_uuid, number=room.id)
    r.alias = room.name
    r.uuid = new_ui_slug(Room)
    r.order = index 
    r.save()

def get_booking_list(pcu):
    av = Cloudbeds(pcu.token)
    i_date = datetime.today()
    e_date = i_date + timedelta(pcu.days)
    result = av.get_bookings(i_date.strftime('%Y-%m-%d'), e_date.strftime('%Y-%m-%d'), property_id=pcu.property_id)
    booking_list = []
    msg = "[0] IMPORTACIÓN MANUAL O CRON"
    for item in result:
        msg += get_or_create_booking(pcu, item["reservationID"], "reservation/created")
        node = CloudbedsBooking(item)
        booking_list.append(node)
    f = open(os.path.join(settings.BASE_DIR, "cloudbeds.log"), "a", encoding='utf-8')
    f.write(msg)
    f.close()
    return booking_list

#def get_booking_list(pcu):
#    #get_or_create_booking(pcu, "8990638557302")
#    #return []
#    i_date = datetime.today()
#    e_date = i_date + timedelta(pcu.days)
#    av = Cloudbeds(pcu.token)
#    result = av.get_bookings(i_date.strftime("%Y-%m-%d"), e_date.strftime("%Y-%m-%d"))
#    booking_list = []
#    i = 0
#    for item in result:
#        i += 1
#        node = CloudbedsBooking(item)
#        node.trace += f"\n -- [0] {item}"
#        node.trace += "\n -- [1] Estado: {}".format(node.status)
#        node.trace += "\n -- [1] Reserva: {}".format(node.id)
#        room_list = get_param(item, "rooms")
#        data_list = []
#        for room in room_list:
#            room_node = CloudbedsBookingRoom(room)
#            guest = av.get_guest(room_node.guest_id)
#            node.trace += f"\n -- [1.1] GUEST: {guest}"
#            guest_node = CloudbedsGuest(guest)
#            # A reservation can have different dates per subreservation.
#            # Keep the scheduled import aligned with webhook processing.
#            node.start, node.end = node.get_subreservation_dates(room_node.subreservation_id)
#            node.trace += create_booking(pcu, room_node, node, guest_node, av, "reservation/created")
#            node.rooms.append(room_node)
#            data_list.append(f"{room_node.name}:{room_node.subreservation_id}")
#        node.trace += send_booking_codes(pcu, av, node.id, data_list)
#        booking_list.append(node)
#    f = open(os.path.join(settings.BASE_DIR, "cloudbeds.log"), "a", encoding='utf-8')
#    f.write(node.trace)
#    f.close()
#    return booking_list
#
def get_room_list(pcu):
    av = Cloudbeds(pcu.token)
    result = av.get_rooms(pcu.property_id)
    room_list = []
    i = 0
    for item in result:
        i += 1
        node = CloudbedsRoom(item)
        create_room(pcu, node, i)
        room_list.append(node)
    return room_list

def _managed_webhooks(client, property_id):
    result = client.get_webhook(property_id)
    if not isinstance(result, dict) or result.get('success') is not True or not isinstance(result.get('data'), list):
        raise CloudbedsAPIError('Cloudbeds did not return the subscription list')

    callback_urls = {END_POINT_URL, settings.MAIN_URL + WEBHOOK_PATH}
    subscriptions = {}
    for item in result['data']:
        owner = item.get('key', {})
        event = item.get('event', {})
        event_name = f"{event.get('entity')}/{event.get('action')}"
        if (owner.get('type') == 'property' and str(owner.get('id')) == property_id
                and item.get('subscriptionData', {}).get('url') in callback_urls
                and event_name in WEBHOOK_EVENTS and item.get('id')):
            subscriptions[str(item['id'])] = event_name
    return subscriptions


def get_webhooks(pcu):
    property_id = normalize_property_id(pcu.property_id)
    subscriptions = _managed_webhooks(Cloudbeds(pcu.token), property_id)
    return [{'id': subscription_id, 'event': event} for subscription_id, event in subscriptions.items()]


def _subscription_id(result):
    if not isinstance(result, dict) or result.get('success') is not True:
        raise CloudbedsAPIError('Cloudbeds rejected a webhook subscription')
    details = result.get('data')
    details = details if isinstance(details, dict) else {}
    for node in (result, details):
        for field in ('subscriptionID', 'subscriptionId', 'id'):
            if node.get(field):
                return str(node[field])
    return None


def set_webhooks(pcu):
    secret = webhook_secret()
    if secret is None:
        raise CloudbedsAPIError('Configure CLOUDBEDS_WEBHOOK_SECRET before registering subscriptions')

    property_id = normalize_property_id(pcu.property_id)
    av = Cloudbeds(pcu.token)
    previous = _managed_webhooks(av, property_id)
    subscriptions = {}
    for event in sorted(WEBHOOK_EVENTS):
        entity, action = event.split('/')
        result = av.set_webhook(entity, action, property_id, secret)
        subscription_id = _subscription_id(result)
        if subscription_id is None:
            current = _managed_webhooks(av, property_id)
            new = {key for key, name in current.items() if name == event and key not in previous}
            if len(new) != 1:
                raise CloudbedsAPIError('Cloudbeds did not identify the authenticated subscription')
            subscription_id = new.pop()
        if subscription_id in subscriptions:
            raise CloudbedsAPIError('Cloudbeds returned the same subscription for multiple events')
        subscriptions[subscription_id] = event

    # Keep the old subscriptions until every authenticated replacement has been accepted.
    for subscription_id in previous.keys() - subscriptions.keys():
        _delete_subscription(av, property_id, subscription_id)

    messages = [f'Suscripción autenticada: {event}' for event in subscriptions.values()]
    for name in ('lockCode', 'lockLink'):
        try:
            result = av.set_custom_field(name)
            if isinstance(result, dict) and result.get('success') is True:
                messages.append(f'Campo configurado: {name}')
                continue
        except CloudbedsAPIError:
            pass
        messages.append(f'Comprueba que el campo {name} existe en Cloudbeds.')
    return messages


def _delete_subscription(client, property_id, subscription_id):
    result = client.delete_webhook(property_id, subscription_id)
    if not isinstance(result, dict) or result.get('success') is not True:
        raise CloudbedsAPIError('Cloudbeds did not confirm removal of a subscription')


def manage_webhook_actions(pcu, payload):
    event = payload['event']
    if event == APP_STATE_EVENT:
        return disabled_connection(pcu)
    if event == 'reservation/deleted':
        return reservation_delete(pcu, payload['reservationID'])
    if event in RESERVATION_EVENTS:
        return get_or_create_booking(pcu, payload['reservationID'], event)


def get_or_create_booking(pcu, ext_id, ev):
    if pcu == None:
        return "\n -- Objeto no encontrado"

    msg = ""
    av = Cloudbeds(pcu.token)
    booking = av.get_booking(ext_id, pcu.property_id)
    if booking.get('propertyID') is not None and str(booking['propertyID']) != pcu.property_id:
        raise CloudbedsAPIError('Cloudbeds returned a reservation for a different property')
    #print(booking)
    #msg += "\n {}".format(booking)
    node = CloudbedsBooking(booking)

    msg += "\n -- [1] Estado: {}".format(node.status)
    msg += "\n -- [1] Reserva: {}".format(booking)
    if node.status == "canceled" or node.status == "check_out":
        #msg += "\n -- Cancelada."
        guest_list = _guests_for_reservation(pcu, ext_id)
        for guest in guest_list:
            msg += "\n -- Borrando: {}".format(guest.ext_id)
            guest.delete_soft()
    else:
        guest_list = get_param(booking, "guestList")
        msg += "\n -- [2] Huéspedes (cloudbeds): {}".format(guest_list)
        data_list = []
        for guest_id in guest_list:
            datas = guest_list[guest_id]
            #msg += "\n DATAS: {}".format(datas)
            guest_node = CloudbedsGuest2(datas)

            room_list = get_param(datas, "rooms")
            msg += "\n --[3] Habitaciones (cloudbeds): {}".format(room_list)
            for room_data in room_list:
                node.start, node.end = node.get_subreservation_dates(room_data["subReservationID"])
                room_node = CloudbedsRoom2(room_data)
                msg_g = create_booking(pcu, room_node, node, guest_node, av, ev)
                msg += "\n {}".format(msg_g)
                data_list.append(f"{room_node.name}:{room_node.subreservation_id}")
            break
        #Envío de códigos de reserva y subreservas
        msg += send_booking_codes(pcu, av, node.id, data_list)
        msg += "\n ESTADO EN EL PROCESAMIENTO: {}".format(get_depth(msg))
        #msg += send_booking_codes(pcu, av, node.id)
    return msg

def _guests_for_reservation(pcu, reservation_id):
    return Guest.objects.filter(
        Q(ext_id=reservation_id) | Q(ext_id__startswith=f'{reservation_id}-'),
        project_id=pcu.project_uuid, deleted=0,
    )


def reservation_delete(pcu, reservation_id):
    for guest in _guests_for_reservation(pcu, reservation_id):
        guest.delete_soft()


def remove_webhooks(pcu):
    property_id = normalize_property_id(pcu.property_id)
    av = Cloudbeds(pcu.token)
    subscriptions = _managed_webhooks(av, property_id)
    for subscription_id in subscriptions:
        _delete_subscription(av, property_id, subscription_id)
    return [f'Suscripción retirada: {event}' for event in subscriptions.values()]


def disabled_connection(pcu):
    # Cloudbeds may revoke the API token before delivering the disconnection event.
    type(pcu).objects.filter(
        pk=pcu.pk, property_id=pcu.property_id, project_uuid=pcu.project_uuid, token=pcu.token,
    ).update(token='', property_id='')


def send_booking_codes(pcu, av, booking_id, data_list):
    msg = ""
    msg = f"\n -- Send Codes: {av.send_codes} --"
    if av.send_codes:
        codes = ""
        links = ""
        #guest_list = av.ids.split(",")
        msg += f"\n -- Envío de códigos: {data_list} --"
        for data in data_list:
            if ":" in data:
                try:
                    datas = data.split(":")
                    msg += f"\n -- Procesando: {datas}"
                    room = datas[0]
                    ext_id = datas[1]
                    if ext_id != "":
                        guest = Guest.objects.filter(ext_id=ext_id, project_id=pcu.project_uuid, deleted=0).first()
                        if guest != None:
                            #lock_code = get_code(pcu, guest.mobile)
                            #msg += "-- CODE: {} - mobile {} - code mobile{}".format(lock_code, guest.mobile, pcu.code_mobile)
                            #err = guest.add_all_key_code(lock_code)
                            #msg += "\n {}".format(err)
                            #if not "Error" in err:
                            codes += "{}:{} ".format(room, guest.lock_code)
                            links += "{}:{} ".format(room, guest.pwa_link)
                except Exception as e:
                    msg += "\n -- Error: {}".format(e)
        if codes != "":
            msg += "\n -- Enviando códigos: {}".format(codes)
            msg += "\n -- Enviando enlaces: {}".format(links)
            av.set_booking_code(booking_id, "lockCode", codes)
            av.set_booking_code(booking_id, "lockLink", links)
            msg += "\n -- Códigos enviados"
    return msg
