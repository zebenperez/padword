from django import template

from padword.commons import show_exc
from guest.models import KeyCode, KeyCard
from guest.wristband_models import WristbandAccessZoneGuest, WristbandAccessZone
from bookings.models import TotemPayment
from padword.commons import user_in_group

register = template.Library()

'''
    Filters
'''
@register.filter
def have_open_band(guest):
    for band in guest.bands.all():
        if not band.is_close:
            return True
    return False


@register.simple_tag
def guest_keycodes_status(guest):
    return guest.keycodes_status

'''
    Inclusion Tags
'''
@register.inclusion_tag('guest/keys/guest-key-codes.html')
def guest_key_codes(guest, lock):
    key_code_list = KeyCode.objects.filter(guest=guest, lock=lock)
    return {'key_code_list': key_code_list,}

@register.inclusion_tag('guest/keys/guest-key-codes-show.html')
def guest_key_codes_show(guest, lock):
    key_code_list = KeyCode.objects.filter(guest=guest, lock=lock)
    return {'key_code_list': key_code_list,}

@register.inclusion_tag('guest/keys/guest-key-cards.html')
def guest_key_cards(guest, lock):
    key_card_list = KeyCard.objects.filter(guest=guest, lock=lock)
    return {'key_card_list': key_card_list, 'guest': guest, 'lock': lock}

#@register.inclusion_tag('guest/bands/access-points.html')
#def guest_access_zones(guest, band):
#    zones = WristbandAccessZone.objects.filter(project_uuid=guest.project_id)
#    return {'obj': guest, 'band': band, 'access_zones': zones,}

@register.inclusion_tag('guest/guest-access-points.html')
def guest_access_points(guest, band, card=""):
    zones = WristbandAccessZone.objects.filter(project_uuid=guest.project_id)
    return {'obj': guest, 'band': band, 'card': card, 'access_zones': zones,}

#@register.inclusion_tag('guest/bands/access-points-active.html')
#def zone_active(guest, zone, band):
#    active = WristbandAccessZoneGuest.objects.filter(guest=guest, zone=zone, code=band.code).first() != None
#    return {'obj': guest, 'zone': zone, 'band': band, 'active': active}

@register.inclusion_tag('guest/guest-access-points-active.html')
def guest_zone_active(guest, zone, band, card):
    active = WristbandAccessZoneGuest.objects.filter(guest=guest, zone=zone, code=band.code).first() != None
    return {'obj': guest, 'zone': zone, 'band': band, 'card': card, 'active': active}


@register.inclusion_tag('guest/bands/paytef-payments.html', takes_context=True)
def guest_band_paytef_payments(context, band):
    """Show the durable Totem/Paytef attempts associated with one wristband."""
    payments = TotemPayment.objects.filter(
        band_id=band.id,
        project_uuid=band.guest.project_id,
    ).order_by('-created_at')
    return {
        'band': band,
        'payments': payments,
        # Releasing an uncertain operation is a financial reconciliation task.
        'can_release': user_in_group(context['request'].user, 'admins'),
    }
