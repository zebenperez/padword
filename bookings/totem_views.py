from django.contrib import auth
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils.translation import ugettext_lazy as _ 
from django.utils import translation

from padword.decorators import group_required
from padword.commons import show_exc, get_or_none, get_param, get_float, reverse_cardkey
from web.models import Project
from bookings.models import Form, FormInstance, TotemPayment, TotemPaymentTicket
from contents.models import ShoppingCart, PaymentType
from guest.models import Guest
from guest.wristband_models import Wristband, WristbandBalance, WristbandBackup, WristbandBackupBalance
from guest.wristband_lib import close_band_by_regime_and_soft_remove
from connector.models import ProjectPaytefUser, ProjectCaldeaUser
from connector.caldea_lib import send_payment as caldea_send_payment
from .tpv_paytef_lib import manage_transaction_detail, PAYTEF_TRANSACTION_TIMEOUT_SECONDS
from .common_lib import user_in_group

from django.conf import settings

import datetime, time
import logging
from decimal import Decimal
from django.db import IntegrityError, transaction
from django.utils import timezone
logger = logging.getLogger(__name__)

TOTEM_LANGUAGE_NAMES = {
    'ca': 'Català',
    'de': 'Deutsch',
    'en': 'English',
    'es': 'Español',
    'fr': 'Français',
    'it': 'Italiano',
    'pt': 'Português',
    'ru': 'Русский',
}
TOTEM_LANGUAGE_FLAGS = {
    'ca': 'ad',
    'en': 'gb',
}


'''
    Bookings client methods
'''
def check_user(user):
    if not user.is_authenticated:
        return False
    if not user_in_group(user, "waiters"):
        return False
    return True


def _totem_default_language(project):
    """Return the first language configured for a project's totem."""
    languages = _totem_languages(project)
    return languages[0]['code'] if languages else None


def _totem_languages(project):
    """Build the language selector from the project's configured languages."""
    languages = []
    seen = set()
    for language in project.get_languages or []:
        code = language.lower()
        if not code or code in seen:
            continue
        seen.add(code)
        base_code = code.split('-', 1)[0]
        languages.append({
            'code': code,
            'name': TOTEM_LANGUAGE_NAMES.get(base_code, code.upper()),
            'flag': TOTEM_LANGUAGE_FLAGS.get(base_code, base_code),
        })
    return languages


def totem_access(request, project_uuid, code=""):
    project = get_or_none(Project, project_uuid, "uuid")
    selected_language = request.GET.get('totem_language_selected') == '1'
    default_language = _totem_default_language(project)

    # Opening the totem always starts in the project's first configured
    # language. A language explicitly selected on this screen is preserved.
    if default_language and not selected_language:
        translation.activate(default_language)
        request.LANGUAGE_CODE = default_language

    context = {'project_uuid': project.uuid}
    #if check_user(request.user):
    #    next_url = reverse("totem-index", kwargs = context)
    #else:
    #    auth.logout(request)
    #    next_url = reverse("totem-start")
    next_url = reverse("totem-start")

    form = Form.objects.filter(form_type__code="totem", form_type__project_uuid=project.uuid).first()
    context["next_url"] = next_url
    context["form"] = form
    context["cat"] = form.get_category
    context["code"] = code
    context["totem_languages"] = _totem_languages(project)
    if code != "":
        request.session["code"] = code
    response = render(request, 'bookings/totem/totem-welcome.html', context)
    if default_language and not selected_language:
        # LocaleMiddleware will use this in the following totem requests.
        response.set_cookie(settings.LANGUAGE_COOKIE_NAME, default_language)
    return response

def totem_start(request):
    return render(request, "bookings/totem/check-band.html", {'project_uuid': request.GET["project_uuid"], 'error': ''})

def totem_check_band(request):
    from django.utils import timezone

    try:
        #print(request.GET)
        project = get_or_none(Project, get_param(request.GET, "project"), "uuid")
        val = get_param(request.GET, "value", "")
        band = Wristband.get_active_by_project(project, reverse_cardkey(val))
        tcod = request.session["code"] if "code" in request.session else ""
        band_err = ""

        #FIXME: traza para eliminar
        now = project.local_date(timezone.now())
        now = now.strftime("%Y-%m-%d %H:%M:%S")
        logger.info(f"[totem_check_band] Hora consulta (GMT): {now} - Valor leído: {val} - Pulsera encontrada: {band}")
        #print(f"--> Lectura de pulsera: {val}")
        #print(f"--> Pulsera: {band}")

        if band == None:
            band_err = _("¡Pulsera no encontrada!")
        elif band.guest == None:
            band_err = _("¡Pulsera no asignada!")
        #elif band.is_close:
        #    band_err = _("¡Esta pulsera ya ha sido cerrada!")
        else:
            gr = band.guest.regimes.first()
            regime = gr.regime if gr != None else None

        form = Form.get_totem(project.uuid)
        context = {'band':band, 'band_err': band_err, 'form': form, 'project': project, 'tcod': tcod}
        return render(request, "bookings/totem/view-band.html", context)
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})

#def add_pay_to_band(band, amount):
#    desc += "Pago realizado a través del Totem de ".format(url, fi.id, fi.get_index)
#    WristbandBalance.objects.create(amount=amount, desc=desc, wristband=band)
    #WristbandBalance.objects.create(amount=(get_float(fi.amount)*-1), desc=desc, wristband=band)

def totem_pay(request):
    project = get_or_none(Project, request.GET["project"], "uuid")
    tcod = request.session["code"] if "code" in request.session else ""

    band = get_or_none(Wristband, request.GET["obj_id"])
    if band == None:
        context = {'err': _('Pulsera no encontrada'), 'project': project, 'tcod': tcod}
        return render(request, "bookings/totem/payment-return.html", context)

    ppu = ProjectPaytefUser.objects.filter(project_uuid=project.uuid).first()
    if ppu == None or ppu.tcod == "":
        context = {'err': _('Datafono no encontrado'), 'project': project, 'tcod': tcod}
        return render(request, "bookings/totem/payment-return.html", context)

    total = band.balance
    band_code = band.code
    regime = band.guest.regime.code if band.guest != None and band.guest.regime != None else ""
    tickets = get_ticket_ids(band)
    payment, already_processing = create_totem_payment(project, band, band_code, regime, tickets, total)
    if already_processing:
        context = {
            'err': _('Ya hay un pago de esta pulsera en curso. Espere a que termine antes de iniciar otro cobro.'),
            'project': project,
            'tcod': tcod,
        }
        return render(request, "bookings/totem/payment-return.html", context)

    try:
        paytef_reference = get_paytef_reference(payment.reference, tickets)
        paytef_payment = manage_transaction_detail(project, -1 * total, paytef_reference, tcod)
        update_totem_payment_from_paytef(payment, paytef_payment, paytef_reference)
        if paytef_payment['state'] != 'approved':
            if paytef_payment['state'] == 'failed':
                context = {'err': _('Pago denegado o cancelado'), 'project': project, 'tcod': tcod}
            else:
                context = {'err': _('No se pudo confirmar el resultado del pago. Puede volver a intentarlo.'), 'project': project, 'tcod': tcod}
            return render(request, "bookings/totem/payment-return.html", context)
    except Exception as e:
        print(e)
        payment.status = TotemPayment.STATUS_UNKNOWN
        payment.error_message = str(e)
        # An error before confirmation is retained for audit but must not
        # prevent the customer from making a new attempt.
        payment.active_key = None
        payment.save(update_fields=['status', 'active_key', 'error_message', 'updated_at'])
        context = {'err': _('No se pudo confirmar el resultado del pago. Puede volver a intentarlo.'), 'project': project, 'tcod': tcod}
        return render(request, "bookings/totem/payment-return.html", context)

    try:
        desc = f'Totem (code: {tcod}): liquidación de importe pendiente'
        band.reset_balance(desc)
        obj = band.make_new_close()
        Wristband.reset_band(band)
        band_close = obj.id if obj != None else ""
        update_tickets_payment(tickets)
        send_caldea_payment(project, band_code, regime, tickets, (-1 * total))
    except Exception as e:
        print(e)
        payment.error_message = str(e)
        payment.save(update_fields=['error_message', 'updated_at'])
        return render(request, "bookings/totem/payment-return.html", {'err': _('Error enviando el pago'), 'project': project})

    payment.status = TotemPayment.STATUS_COMPLETED
    payment.active_key = None
    payment.save(update_fields=['status', 'active_key', 'updated_at'])

    context = {'err': '', 'project': project, 'band': band.code, 'total': total, 'band_close': band_close, 'tcod': tcod}
    return render(request, "bookings/totem/payment-return.html", context)

def totem_view_ticket(request):
    #import re
        #match = re.search(r"data-obj_id='(\d+)'", band.desc)
        #fi_id = match.group(1) if match else None

        #fi = FormInstance.objects.get(pk = fi_id)
    try:
        band = get_or_none(WristbandBalance, get_param(request.GET, "obj_id"))
        fi = FormInstance.objects.get(pk = band.ticket_id)
        items = ShoppingCart.objects.filter(form_instance_id=fi.pk)
        context = {'fi': fi, 'index': "0", 'project_uuid': fi.form.project.uuid, 'items':items}
        return render(request, 'bookings/totem/view-ticket.html', context)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

def totem_print_pay(request):
    try:
        project = get_or_none(Project, get_param(request.GET, "project_uuid"), "uuid")
        band_close = get_or_none(WristbandBackup, get_param(request.GET, "band_close"))
        band = get_param(request.GET, "band")
        total = get_param(request.GET, "total")
        tcod = request.session["code"] if "code" in request.session else ""

        now = datetime.datetime.now()
        balances = band_close.balances.all()
        #b = Wristband.objects.filter(code=band).first()
        #balances = b.balances.all()
        pcu = ProjectCaldeaUser.objects.filter(project_uuid=project.uuid).first()
        context = {'project': project, 'band': band, 'total': total, 'date': now, 'balances': balances, 'pcu': pcu, 'tcod': tcod}
        return render(request, 'bookings/totem/print-pay.html', context)
    except Exception as e:
        print(e)
        logger.error("[bookings-print-ticket] {}".format(str(e)))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

'''
    COMMONS
'''
def get_ticket_ids(band):
    ticket_ids = []
    for item in band.balances.all():
        ticket_id = item.ticket_id
        if ticket_id != "" and ticket_id not in ticket_ids:
            ticket_ids.append(ticket_id)
    return ticket_ids


def get_paytef_reference(payment_reference, tickets):
    """Include the local ticket IDs in Paytef's transaction reference."""
    if not tickets:
        return payment_reference
    return '{}|T:{}'.format(payment_reference, ','.join(str(ticket_id) for ticket_id in tickets))


def create_totem_payment(project, band, band_code, regime, tickets, total):
    """Create a payment attempt, only blocking a currently running charge."""
    active_key = '{}:{}'.format(project.uuid, band.id)
    try:
        with transaction.atomic():
            active_payment = TotemPayment.objects.select_for_update().filter(active_key=active_key).first()
            if active_payment != None:
                still_polling = (
                    active_payment.status == TotemPayment.STATUS_PROCESSING and
                    active_payment.created_at >= timezone.now() - datetime.timedelta(seconds=PAYTEF_TRANSACTION_TIMEOUT_SECONDS)
                )
                # A confirmed charge remains protected while the local
                # settlement finishes. Failed and timed-out attempts are
                # historical records, not locks on the wristband.
                if still_polling or active_payment.status == TotemPayment.STATUS_APPROVED:
                    return active_payment, True
                active_payment.active_key = None
                active_payment.save(update_fields=['active_key', 'updated_at'])

            payment = TotemPayment.objects.create(
                project_uuid=project.uuid,
                band_id=band.id,
                band_code=band_code,
                regime=regime,
                total=Decimal(str(abs(total))),
                active_key=active_key,
            )
            payment.reference = 'TOT-{}-B{}'.format(payment.pk, band.id)
            payment.save(update_fields=['reference', 'updated_at'])
            for ticket in tickets:
                fi = FormInstance.objects.filter(pk=ticket).first()
                TotemPaymentTicket.objects.create(
                    payment=payment,
                    ticket_id=ticket,
                    ticket_number=fi.get_index if fi != None else '',
                )
            return payment, False
    except IntegrityError:
        return TotemPayment.objects.get(active_key=active_key), True


def update_totem_payment_from_paytef(payment, paytef_payment, transaction_reference):
    result = paytef_payment.get('result') or {}
    info = paytef_payment.get('info') or {}
    card_numbering = result.get('cardNumbering') or {}
    payment.paytef_session_id = paytef_payment.get('session_id', '')
    payment.paytef_operation_number = str(result.get('operationNumber', result.get('operation_number', '')) or '')
    payment.paytef_authorisation_code = str(result.get('authorisationCode', result.get('authorizationCode', '')) or '')
    payment.paytef_card = result.get('hiddenCardNumber', card_numbering.get('hiddenCardNumber', '')) or ''
    payment.paytef_result = {
        'transaction_reference': transaction_reference,
        'info': info,
        'result': result,
        'poll_response': paytef_payment.get('poll_response') or {},
    }
    payment.status = {
        'approved': TotemPayment.STATUS_APPROVED,
        'failed': TotemPayment.STATUS_FAILED,
        'unknown': TotemPayment.STATUS_UNKNOWN,
    }[paytef_payment['state']]
    if paytef_payment['state'] == 'approved':
        payment.paid_at = timezone.now()
    if paytef_payment['state'] in ('failed', 'unknown'):
        # The result is still retained above, but a negative or timed-out
        # attempt must not prevent a new charge after the one-minute poll.
        payment.active_key = None
    payment.save()
 
def update_tickets_payment(tickets):
    try:
        pt = PaymentType.objects.filter(code="09").first() #Pago en totem
        if pt != None:
            for ticket in tickets:
                fi = FormInstance.objects.get(pk = ticket)
                fi.payment_type = pt
                fi.save()
    except Exception as e:
        print(e)

def send_caldea_payment(project, band_code, regime, tickets, total):
    pcu = ProjectCaldeaUser.objects.filter(project_uuid=project.uuid).first()
    if pcu != None and pcu.client_id != "":
        caldea_send_payment(pcu, reverse_cardkey(band_code), regime, tickets, total)
