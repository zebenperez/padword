import hmac
import re

from django.conf import settings


WEBHOOK_HEADER = 'X-Padword-Cloudbeds-Token'
MAX_WEBHOOK_BYTES = 64 * 1024
RESERVATION_EVENTS = {
    'reservation/created', 'reservation/status_changed', 'reservation/dates_changed',
    'reservation/accommodation_changed', 'reservation/custom_fields_changed', 'reservation/deleted',
}
APP_STATE_EVENT = 'integration/appstate_changed'
PROPERTY_KEYS = ('propertyID', 'propertyId', 'propertyID_str', 'propertyId_str')
RESERVATION_KEYS = ('reservationID', 'reservationId')


def webhook_secret():
    value = settings.CLOUDBEDS_WEBHOOK_SECRET
    return value.encode() if isinstance(value, str) and len(value) >= 32 and value == value.strip() else None


def normalize_property_id(value):
    if type(value) not in (str, int):
        raise ValueError('Invalid Cloudbeds property ID')
    value = str(value)
    if re.fullmatch(r'[1-9][0-9]{0,29}', value) is None:
        raise ValueError('Invalid Cloudbeds property ID')
    return value


def property_token(secret, property_id):
    context = f'cloudbeds-webhook-v1:{normalize_property_id(property_id)}'
    return hmac.digest(secret, context.encode('ascii'), 'sha256').hex()


def property_id_from_payload(payload):
    values = {normalize_property_id(payload[key]) for key in PROPERTY_KEYS if key in payload}
    if len(values) != 1:
        raise ValueError('Missing or inconsistent Cloudbeds property ID')
    return values.pop()


def reservation_id_from_payload(payload):
    values = set()
    for key in RESERVATION_KEYS:
        if key not in payload:
            continue
        value = payload[key]
        if type(value) not in (int, str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}', str(value)) is None:
            raise ValueError('Invalid Cloudbeds reservation ID')
        values.add(str(value))
    if len(values) != 1:
        raise ValueError('Missing or inconsistent Cloudbeds reservation ID')
    return values.pop()
