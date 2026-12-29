from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import connections
from django.http import Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.translation import ugettext_lazy as _ 
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from datetime import datetime
from secrets import compare_digest

from padword.commons import show_exc, get_or_none, get_param, get_random_digits, reverse_cardkey
from padword.email_lib import send_email
from padword.decorators import group_required
from padword.project_access import GLOBAL_ADMIN_GROUPS, authorized_projects, object_or_404, project_object_or_404
from contents.models import ItemInCat
from web.log_files import archived_log_names
from web.models import Project, ProjectUser, ProjectAux
from web.models_lock import Lock, LockRecord
from guest.models import Guest
from guest.wristband_models import WristbandAccessZone, Wristband, WristbandAccessZoneGuest
from .models import ProjectAvantioUser, ProjectAvaibookUser, ProjectWinhotelUser, ProjectMewsUser, ProjectCloudbedsUser
from .models import ProjectPaytefUser, ProjectZktecoUser, ProjectRoomraccoonUser, ProjectOctorateUser
from .avantio_lib import get_booking_list, get_booking_notif, send_link
from .avaibook_lib import get_accommodation_list, manage_booking_from_webhook, get_booking_list as av_get_booking_list, WEBHOOK_TOKEN
from .winhotel_lib import get_booking_list as wh_get_booking_list, import_item_prices as wh_import_item_prices
from .winhotel_lib import get_booking_new_list as wh_get_booking_new_list, get_booking_day_list as wh_get_booking_day_list
from .winhotel_lib import get_booking_range_list as wh_get_booking_range_list, send_liq as wh_send_liq
from .mews_lib import get_booking_list as mw_get_booking_list, cancel_booking_list as mw_cancel_booking_list
from .mews_lib import get_room_list as mw_get_room_list
from .cloudbeds_lib import get_booking_list as cb_get_booking_list, get_room_list as cb_get_room_list
from .cloudbeds_lib import manage_webhook_actions as cb_manage_webhook_actions
from .cloudbeds_auth import (
    APP_STATE_EVENT, MAX_WEBHOOK_BYTES, RESERVATION_EVENTS, WEBHOOK_HEADER,
    property_id_from_payload, property_token, reservation_id_from_payload, webhook_secret,
)
from .octorate_lib import get_booking_list as oc_get_booking_list, get_room_list as oc_get_room_list
from .paytef_lib import get_config as pay_get_config, get_status as pay_get_status, start_trans as pay_start_trans, get_token as pay_get_token
from .zkteco_lib import add_person as zk_add_person
from .roomraccoon import roomraccoon_get_soap_response, roomraccoon_get_soap_header, roomraccoon_get_soap_body, roomraccoon_parse_soap_reservation, roomraccoon_manage_booking

import json, os, csv, threading, logging, re


logger = logging.getLogger("padword.connector.ttlock")
cloudbeds_logger = logging.getLogger('padword.connector.cloudbeds')


'''
    Avantio
'''
def avantio_write_log(result):
    f = open(os.path.join(settings.BASE_DIR, "avantio.log"), "a", encoding='utf-8')
    f.write(result)
    f.close()

@group_required("admins", "projects")
def avantio_get_booking_list(request, project_uuid):
    try:
        booking_list, err = get_booking_list(project_uuid)

        pau = ProjectAvantioUser.objects.filter(project_uuid=project_uuid).first()
        if pau != None and pau.email != "":
            project = get_or_none(Project, project_uuid, "uuid")
            result = "Importación Manual {} {}\n".format(project.name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            result += "-----------------------------------------------------"
            result += render_to_string('avantio/booking-log.html', {'booking_list': booking_list, "error": err})
            subject = "Importación {} {}".format(project.name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            send_email(subject, result, settings.EMAIL_FROM_DEFAULT, [pau.email])
            #send_email(subject, result, "no-reply@padword.es", [pau.email])
            avantio_write_log(result)

        return render(request, 'avantio/booking-list.html', {'booking_list': booking_list, "error": err})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def avantio_get_booking_notif(request, project_uuid):
    try:
        booking_list = get_booking_notif(project_uuid)

        pau = ProjectAvantioUser.objects.filter(project_uuid=project_uuid).first()
        if pau != None and pau.email != "":
            project = get_or_none(Project, project_uuid, "uuid")
            result = "Notificatión Manual {} {}\n".format(project.name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            result += "-----------------------------------------------------"
            result += render_to_string('avantio/booking-log.html', {'booking_list': booking_list})
            avantio_write_log(result)

        return render(request, 'avantio/booking-notif.html', {'booking_list': booking_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


@group_required("admins")
def avantio_send_link(request, project_uuid, guest_uuid):
    try:
        resp = send_link(project_uuid, guest_uuid)
        return HttpResponse(resp)
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def avantio_log(request):
    f = open(os.path.join(settings.BASE_DIR, "avantio.log"), "r", encoding='utf-8')
    text = f.read()
    return render(request, 'cron-log.html', {'text': text, 'log_list': archived_log_names('avantio')})

'''
    Avaibook
'''
@group_required("admins", "projects")
def avaibook_get_booking_list(request, project_uuid):
    try:
        pau = get_or_none(ProjectAvaibookUser, project_uuid, "project_uuid")
        booking_list = av_get_booking_list(pau)
        return render(request, 'avaibook/booking-list.html', {'booking_list': booking_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def avaibook_get_accommodation_list(request, project_uuid):
    try:
        pau = get_or_none(ProjectAvaibookUser, project_uuid, "project_uuid")
        item_list = get_accommodation_list(pau)
        return render(request, 'avaibook/accommodation-list.html', {'item_list': item_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@csrf_exempt
@require_POST
#@non_atomic_requests
def avaibook_get_booking(request):
    f = open(os.path.join(settings.BASE_DIR, "avaibook.log"), "a", encoding='utf-8')
    f.write("\n---------------------------------------")
    f.write("\n{} - Recibida reserva de avaibook".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    f.write("\n{}".format(request.headers))

    given_token = request.headers.get("Avaibook-Webhook-Token", "")
    if not compare_digest(given_token, WEBHOOK_TOKEN):
        f.write("\nToken no valido".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        return HttpResponseForbidden(
            "Incorrect token in Avaibook-Webhook-Token header.",
            content_type="text/plain",
        )

    booking = json.loads(request.body)
    f.write("\n{}".format(booking))

    try:
        #pau = get_or_none(ProjectAvaibookUser, settings.AVAIBOOK_ID, "project_uuid")
        pau = get_or_none(ProjectAvaibookUser, booking["owner_id"], "owner")
        err = manage_booking_from_webhook(pau, booking)
        if err != "":
            f.write("\nError Lock: {}".format(err))
        f.write("\nBooking created!")
    except Exception as e:
        f.write("\nError: {}".format(e))

    return HttpResponse("Message received okay.", content_type="text/plain")

@group_required("admins")
def avaibook_log(request):
    f = open(os.path.join(settings.BASE_DIR, "avaibook.log"), "r", encoding='utf-8')
    text = f.read()
    return render(request, 'cron-log.html', {'text': text, 'log_list': archived_log_names('avaibook')})

'''
    Winhotel
'''
@group_required("admins", "projects")
@require_POST
def winhotel_get_booking_list(request, project_uuid):
    project = get_object_or_404(authorized_projects(request.user), uuid=project_uuid)
    pau = get_object_or_404(ProjectWinhotelUser, project_uuid=project.uuid)
    if not pau.source_code:
        raise Http404
    try:
        #booking_list, err = wh_get_booking_list(pau, "1")
        #booking_list, err = wh_get_booking_new_list(pau, "1")
        booking_list, err = wh_get_booking_range_list(pau, "1")
        return render(request, 'winhotel/booking-list.html', {'booking_list': booking_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
@require_POST
def winhotel_get_day_booking_list(request):
    projects = authorized_projects(request.user)
    pwu = project_object_or_404(ProjectWinhotelUser, request.POST.get('obj_id'), projects)
    source = request.POST.get('source') or pwu.source_code
    target = request.POST.get('target') or pwu.target_code
    if not (request.user.is_superuser or request.user.groups.filter(name__in=GLOBAL_ADMIN_GROUPS).exists()):
        if not source or (source, target) != (pwu.source_code, pwu.target_code):
            return HttpResponseForbidden('Winhotel configuration is restricted to this project.')
    try:
        date = request.POST["date"]
        booking_list, err = wh_get_booking_day_list(pwu, "1", source, target, date)
        return render(request, 'winhotel/booking-list.html', {'booking_list': booking_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


@group_required("admins", "projects")
def winhotel_import_items(request, project_uuid):
    project = get_object_or_404(authorized_projects(request.user), uuid=project_uuid)
    pau = get_object_or_404(ProjectWinhotelUser, project_uuid=project.uuid)
    updated = []
    not_updated = []
    if request.POST:
        file = request.FILES['file']
        updated, not_updated = wh_import_item_prices(file, project_uuid, pau.update_all_prices)
    return render(request, 'winhotel/items-import.html', {'project_uuid': project_uuid, 'updated': updated, 'not_updated': not_updated})

def winhotel_get_total_by_source(date, pt, i_list, project_uuid, pos_uuid):
    from bookings.models import Form, FormInstance
    from contents.models import ShoppingCart
    from django.db.models import Sum

    d = date.strftime("%Y-%m-%d")
    ini = datetime.strptime(f'{d} 00:00:00', "%Y-%m-%d %H:%M:%S")
    end = datetime.strptime(f'{d} 23:59:59', "%Y-%m-%d %H:%M:%S")
    forms = Form.objects.filter(form_type__project_uuid=project_uuid, form_type__code='tpv').values('uuid')
    fi_list = FormInstance.objects.filter(
        form_uuid__in=forms, pos_uuid=pos_uuid, date__range=(ini, end),
        payment_type__code=pt, status_list__isnull=False,
    ).values_list('id', flat=True)
    #print("--A--")
    #print(pt)
    #print(date)
    #print(fi_list)
    #print(i_list)
    amount = ShoppingCart.objects.filter(form_instance_id__in=fi_list, item__ext_id__in=i_list).aggregate(total_price_sum=Sum('total_price'))
    return amount['total_price_sum'] if amount['total_price_sum'] != None else 0

def winhotel_liq_params(name, code, source, cash_code, total):
    source_document = f'LIQUIDACIÓN {name}'
    date = datetime.today().strftime("%Y-%m-%d")
    _send_charge_params = {
        "ExternalCharge": {
            "CreditContact": {
                "RoomCode": "ZTPV",
                "ContactName": name ,
                "ContactId": code,
                "HasCredit": "true",
            },
            "Source": source,
            "SourceDocument": source_document,
            "Date": date,
            "TotalAmount": total,
            "CashCode": cash_code
        }
    }
    return _send_charge_params

@group_required("admins", "projects")
@require_POST
def winhotel_send_liq(request, project_uuid, pos_code):
    from django.utils import timezone 
    from contents.models import PosCodeItem, PointOfSale

    project = get_object_or_404(authorized_projects(request.user), uuid=project_uuid)
    pwu = get_object_or_404(ProjectWinhotelUser, project_uuid=project.uuid)
    pos = PointOfSale.objects.filter(ext_code=pos_code, project_uuid=project.uuid).first()
    if pos is None:
        raise Http404
    res2 = []
    pci_list = PosCodeItem.objects.filter(project_uuid=project_uuid, pos=pos_code)
    sources = {}
    for item in pci_list:
        if item.code not in sources:
            sources[item.code] = {"name": item.name, "items":[]}
        sources[item.code]["items"].append(item.item_id)
    total = 0
    total_cash = 0
    total_card = 0
    for key in sources.keys():
        #print(f"Source: {key} - Items: {sources[key]['items']}")
        ta_cash = winhotel_get_total_by_source(timezone.localdate(), "01", sources[key]['items'], project.uuid, pos.uuid)
        ta_cash_disc = winhotel_get_total_by_source(timezone.localdate(), "0401", sources[key]['items'], project.uuid, pos.uuid)
        ta_card = winhotel_get_total_by_source(timezone.localdate(), "02", sources[key]['items'], project.uuid, pos.uuid)
        ta_card_disc = winhotel_get_total_by_source(timezone.localdate(), "0402", sources[key]['items'], project.uuid, pos.uuid)
        #print(f"Res: {ta_cash} {ta_cash_disc} {ta_card} {ta_card_disc}")
        total_a = ta_cash + ta_card + ta_cash_disc + ta_card_disc

        dic = winhotel_liq_params(pos.name, pos.contact_code, f'LIQ-{key}', "COBROS", total_a)
        res2.append(dic)
        wh_send_liq(pwu, dic)

        total_cash += ta_cash + ta_cash_disc 
        total_card += ta_card + ta_card_disc
        #total += total_cash + total_card 
        total += total_a
        #print(f"Source: {key} -Total: {total} {total_cash} {total_card}")

    dic = winhotel_liq_params(pos.name, pos.contact_code, "TOTAL", "---", total)
    res2.append(dic)
    wh_send_liq(pwu, dic)
    dic = winhotel_liq_params(pos.name, pos.contact_code, "TOTAL CASH", "CASH", total_cash)
    res2.append(dic)
    wh_send_liq(pwu, dic)
    dic = winhotel_liq_params(pos.name, pos.contact_code, "TOTAL CARD", "CARD", total_card)
    res2.append(dic)
    wh_send_liq(pwu, dic)

    liq_list = "<pre>{}</pre>".format(json.dumps(res2, indent=4, ensure_ascii=False))
    return render(request, 'winhotel/booking-liq.html', {'liq_list': liq_list})
    #return HttpResponse( "<pre>{}</pre>".format( json.dumps(res2, indent=4, ensure_ascii=False)))

#def winhotel_liq_params(name, code, source, cash_code, total):
#    res = f"<br/>"
#    source_document = f'Punto de venta {name}'
#    date = datetime.today().strftime("%Y-%m-%d")
#    res += f"<br/> contact_name = {name}"
#    res += f"<br/> contact_id = {code}"
#    res += f"<br/> source = {source}"
#    res += f"<br/> source_document = Punto de venta {source_document}"
#    res += f"<br/> date = {date}"
#    res += f"<br/> total_amount = {total}"
#    res += f"<br/> cash_code = {cash_code}"
#    #print(f'contact_name = {name}')
#    #print(f'contact_id = {code}')
#    #print(f'source = {source}')
#    #print(f'source_document = Punto de venta {source_document}')
#    #print(f'date = {date}')
#    #print(f'total_amount = {total}')
#    #print(f'cash_code = {cash_code}')
#    _send_charge_params = {
#        "ExternalCharge": {
#            "CreditContact": {
#                "RoomCode": "",
#                "ContactName": name ,
#                "ContactId": code,
#                "HasCredit": "true",
#            },
#            "Source": source,
#            "SourceDocument": source_document,
#            "Date": date,
#            "TotalAmount": total,
#            "CashCode": cash_code
#        }
#    }
#    res = f"{_send_charge_params}"
#    return json.dumps(res, indent=4, ensure_ascii=False)
#    return res
#
#
#@group_required("admins", "projects")
#def winhotel_send_liq(request, project_uuid, pos_code):
#    from django.utils import timezone 
#    from contents.models import PosCodeItem, PointOfSale
#
#    res = ""
#    res2 = []
#    pwu = ProjectWinhotelUser.objects.filter(project_uuid=project_uuid).first()
#    pos = get_or_none(PointOfSale, pos_code, "ext_code")
#    #print(pwu)
#    res += f"<br/> {pwu.project_uuid}"
#    #print(pos_code)
#    res += f"<br/> {pos_code}"
#    pci_list = PosCodeItem.objects.filter(project_uuid=project_uuid, pos=pos_code)
#    #print(len(pci_list))
#    sources = {}
#    for item in pci_list:
#        if item.code not in sources:
#            sources[item.code] = {"name": item.name, "items":[]}
#        sources[item.code]["items"].append(item.item_id)
#    total = 0
#    total_cash = 0
#    total_card = 0
#    for key in sources.keys():
#        ta_cash = winhotel_get_total_by_source(timezone.localdate(), "01", sources[key]['items'])
#        ta_cash_disc = winhotel_get_total_by_source(timezone.localdate(), "0401", sources[key]['items'])
#        ta_card = winhotel_get_total_by_source(timezone.localdate(), "02", sources[key]['items'])
#        ta_card_disc = winhotel_get_total_by_source(timezone.localdate(), "0402", sources[key]['items'])
#        total_a = ta_cash + ta_card + ta_cash_disc + ta_card_disc
#
#        res += f"<hr/>"
#        #print(key)
#        res += f"<br/> {key}"
#        #print(sources[key])
#        res += f"<br/> {sources[key]}"
#        res += winhotel_liq_params(pos.name, pos.contact_code, f'LIQ-{key}', "COBROS", total_a)
#        res2.append(winhotel_liq_params(pos.name, pos.contact_code, f'LIQ-{key}', "COBROS", total_a))
#
#        total_cash += ta_cash + ta_cash_disc 
#        total_card += ta_card + ta_card_disc
#        total += total_cash + total_card 
#
##        total_amount = winhotel_get_total_by_source(timezone.localdate(), "01", sources[key]['items'])
##        total_amount_disc = winhotel_get_total_by_source(timezone.localdate(), "0401", sources[key]['items'])
##        total_a = total_amount + total_amount_disc
##        cash_code = "CASH"
##        print(f'total_amount = {total_a}')
##        res += f"<br/> total_amount = {total_a}"
##        print(f'cash_code = {cash_code}')
##        res += f"<br/> cash_code = {cash_code}"
##
##        total_amount = winhotel_get_total_by_source(timezone.localdate(), "02", sources[key]['items'])
##        total_amount_disc = winhotel_get_total_by_source(timezone.localdate(), "0402", sources[key]['items'])
##        total_a = total_amount + total_amount_disc
##        cash_code = "CARD"
##        print(f'total_amount = {total_a}')
##        res += f"<br/> total_amount = {total_a}"
##        print(f'cash_code = {cash_code}')
##        res += f"<br/> cash_code = {cash_code}"
#
#        #wh_send_liq(pwu, contact_name, contact_id, source, source_document, date, total_amount, cash_code)
#
#    res += f"<hr/>"
#    res += winhotel_liq_params(pos.name, pos.contact_code, "TOTAL", "---", total)
#    res += f"<hr/>"
#    res += winhotel_liq_params(pos.name, pos.contact_code, "TOTAL CASH", "CASH", total_cash)
#    res += f"<hr/>"
#    res += winhotel_liq_params(pos.name, pos.contact_code, "TOTAL CARD", "CARD", total_card)
#    res2.append(winhotel_liq_params(pos.name, pos.contact_code, "TOTAL", "---", total))
#    res2.append(winhotel_liq_params(pos.name, pos.contact_code, "TOTAL CASH", "CASH", total_cash))
#    res2.append(winhotel_liq_params(pos.name, pos.contact_code, "TOTAL CARD", "CARD", total_card))
#    return HttpResponse(res2)
#

@group_required("admins")
def winhotel_log(request):
    f = open(os.path.join(settings.BASE_DIR, "winhotel.log"), "r", encoding='utf-8')
    text = f.read()
    return render(request, 'cron-log.html', {'text': text, 'log_list': archived_log_names('winhotel')})

#    updated = []
#    not_updated = []
#    if request.POST:
#        file = request.FILES['file']
#        decoded_file = file.read().decode('latin-1').splitlines()
#        for line in decoded_file:
#            update = False
#            dic_line = line.split(";")
#            #print("{} - {}".format(dic_line[3], dic_line[5]))
#            try:
#                ic_list = ItemInCat.objects.filter(category__project_uuid = project_uuid, item__ext_id = int(dic_line[3]))
#                for ic in ic_list:
#                    ic.item.price = float(dic_line[5].replace(",", "."))
#                    ic.item.save()
#                    update = True
#            except Exception as e:
#                print(e)
#            if update:
#                updated.append(dic_line)
#            else:
#                not_updated.append(dic_line)
#    return render(request, 'winhotel/items-import.html', {'project_uuid': project_uuid, 'updated': updated, 'not_updated': not_updated})

'''
    Mews
'''
def mews_write_log(result):
    f = open(os.path.join(settings.BASE_DIR, "mews.log"), "a", encoding='utf-8')
    f.write(result)
    f.close()

@group_required("admins", "projects")
def mews_get_booking_list(request, project_uuid):
    try:
        pmu = get_or_none(ProjectMewsUser, project_uuid, "project_uuid")
        result = "Importación Manual {} {}\n".format(pmu.project.name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        result += "-----------------------------------------------------"

        booking_list = mw_get_booking_list(pmu)

        result += render_to_string('mews/booking-log.html', {'booking_list': reversed(booking_list),})
        mews_write_log(result)
        return render(request, 'mews/booking-list.html', {'booking_list': booking_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def mews_cancel_booking_list(request, project_uuid):
    try:
        pmu = get_or_none(ProjectMewsUser, project_uuid, "project_uuid")
        booking_list = mw_cancel_booking_list(pmu)
        return render(request, 'mews/booking-list.html', {'booking_list': booking_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def mews_get_room_list(request, project_uuid):
    try:
        pmu = get_or_none(ProjectMewsUser, project_uuid, "project_uuid")
        room_list = mw_get_room_list(pmu)
        return render(request, 'mews/room-list.html', {'item_list': room_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


@group_required("admins", "projects")
def mews_email_template(request, project_uuid, guest_uuid):
    from .mews_lib import send_email_code

    project = get_or_none(Project, project_uuid, "uuid")
    #guest = Guest.objects.filter(project_id=project_uuid).first()
    guest = get_or_none(Guest, guest_uuid, "UUID")
    pmu = ProjectMewsUser.objects.filter(project_uuid=project_uuid).first()
    email = send_email_code(guest, "1234", pmu)
    return HttpResponse(email)
    #lang = guest.language or "es"
    #translation.activate(lang)
    #return render(request, 'mews/email_template.html', {'guest': guest, 'project': project, 'pmu': pmu})

@group_required("admins")
def mews_log(request):
    f = open(os.path.join(settings.BASE_DIR, "mews.log"), "r", encoding='utf-8')
    text = f.read()
    return render(request, 'cron-log.html', {'text': text, 'log_list': archived_log_names('mews')})


'''
    Cloudbeds
'''
@group_required("admins", "projects")
def cloudbeds_get_booking_list(request, project_uuid):
    project = get_object_or_404(authorized_projects(request.user), uuid=project_uuid)
    pcu = get_object_or_404(ProjectCloudbedsUser, project_uuid=project.uuid)
    try:
        booking_list = cb_get_booking_list(pcu)
        return render(request, 'cloudbeds/booking-list.html', {'booking_list': booking_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def cloudbeds_get_room_list(request, project_uuid):
    project = get_object_or_404(authorized_projects(request.user), uuid=project_uuid)
    pcu = get_object_or_404(ProjectCloudbedsUser, project_uuid=project.uuid)
    try:
        item_list = cb_get_room_list(pcu)
        return render(request, 'cloudbeds/room-list.html', {'item_list': item_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

def cloudbeds_manage_webhook(connection_id, project_uuid, booking):
    property_id = booking['propertyID']
    try:
        pcu = ProjectCloudbedsUser.objects.filter(
            pk=connection_id, property_id=property_id, project_uuid=project_uuid,
        ).exclude(token='').first()
        if pcu is not None:
            cb_manage_webhook_actions(pcu, booking)
            cloudbeds_logger.info('Processed %s for property %s', booking['event'], property_id)
    except Exception as exc:
        cloudbeds_logger.error('Processing %s for property %s failed (%s)', booking['event'], property_id, type(exc).__name__)
    finally:
        connections.close_all()

@csrf_exempt
@require_POST
def cloudbeds_webhook(request):
    secret = webhook_secret()
    if secret is None:
        return HttpResponse(status=503)
    supplied_token = request.headers.get(WEBHOOK_HEADER, '')
    if re.fullmatch(r'[0-9a-f]{64}', supplied_token) is None:
        return HttpResponse(status=401)
    try:
        content_length = request.META.get('CONTENT_LENGTH') or '0'
        if int(content_length) > MAX_WEBHOOK_BYTES:
            return HttpResponse(status=413)
        body = request.body
        if len(body) > MAX_WEBHOOK_BYTES:
            return HttpResponse(status=413)
        payload = json.loads(body)
        if not isinstance(payload, dict):
            return HttpResponse(status=400)
        property_id = property_id_from_payload(payload)
    except RequestDataTooBig:
        return HttpResponse(status=413)
    except (ValueError, RecursionError):
        return HttpResponse(status=400)

    if not compare_digest(property_token(secret, property_id), supplied_token):
        return HttpResponse(status=401)

    event = payload.get('event')
    if not isinstance(event, str) or not event:
        return HttpResponse(status=400)
    if event not in RESERVATION_EVENTS and event != APP_STATE_EVENT:
        return HttpResponse(status=204)

    booking = {'event': event, 'propertyID': property_id}
    if event in RESERVATION_EVENTS:
        try:
            booking['reservationID'] = reservation_id_from_payload(payload)
        except ValueError:
            return HttpResponse(status=400)
    elif (payload.get('newState') != 'disabled' or not settings.CLOUDBEDS_CLIENT_ID
          or str(payload.get('clientID')) != str(settings.CLOUDBEDS_CLIENT_ID)):
        return HttpResponse(status=204)

    try:
        pcu = ProjectCloudbedsUser.objects.get(property_id=property_id)
    except ProjectCloudbedsUser.DoesNotExist:
        return HttpResponse(status=404)
    except ProjectCloudbedsUser.MultipleObjectsReturned:
        cloudbeds_logger.error('Conflicting configuration for property %s', property_id)
        return HttpResponse(status=503)
    if not pcu.token or not Project.objects.filter(uuid=pcu.project_uuid).exists():
        return HttpResponse(status=404)

    try:
        threading.Thread(
            target=cloudbeds_manage_webhook, args=(pcu.pk, pcu.project_uuid, booking), daemon=True,
        ).start()
    except RuntimeError:
        return HttpResponse(status=503)
    return JsonResponse({'status': 'OK'})

@group_required("admins")
def cloudbeds_log(request):
    f = open(os.path.join(settings.BASE_DIR, "cloudbeds.log"), "r", encoding='utf-8')
    text = f.read()
    return render(request, 'cron-log.html', {'text': text, 'log_list': archived_log_names('cloudbeds')})

'''
    Octorate
'''
@group_required("admins", "projects")
def octorate_get_booking_list(request, project_uuid):
    try:
        pou = get_or_none(ProjectOctorateUser, project_uuid, "project_uuid")
        booking_list = oc_get_booking_list(pou)
        return render(request, 'octorate/booking-list.html', {'booking_list': booking_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def octorate_get_room_list(request, project_uuid):
    try:
        pau = get_or_none(ProjectOctorateUser, project_uuid, "project_uuid")
        item_list = oc_get_room_list(pau)
        return render(request, 'octorate/room-list.html', {'item_list': item_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@csrf_exempt  
def octorate_update_token(request):
    f = open(os.path.join(settings.BASE_DIR, "octorate.log"), "a", encoding='utf-8')
    f.write("\n---------------------------------------")
    f.write("\n{} - Evento de octorate".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    #f.write(str(request.GET))
    f.write(str(request.POST))
    return HttpResponse("OK")

@group_required("admins")
def octorate_log(request):
    f = open(os.path.join(settings.BASE_DIR, "octorate.log"), "r", encoding='utf-8')
    text = f.read()
    return render(request, 'cron-log.html', {'text': text, 'log_list': archived_log_names('octorate')})


'''
    Paytef
'''
@group_required("admins", "projects")
def paytef_get_config(request, project_uuid):
    try:
        ppu = get_or_none(ProjectPaytefUser, project_uuid, "project_uuid")
        config = pay_get_config(ppu)
        return render(request, 'paytef/config.html', {'config': config})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def paytef_pinpad_status(request, project_uuid):
    try:
        ppu = get_or_none(ProjectPaytefUser, project_uuid, "project_uuid")
        config = pay_get_status(ppu)
        return render(request, 'paytef/config.html', {'config': config})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def paytef_test_transfer(request, project_uuid):
    try:
        ppu = get_or_none(ProjectPaytefUser, project_uuid, "project_uuid")
        is_ok, config = pay_start_trans(ppu)
        return render(request, 'paytef/transfer.html', {'is_ok': is_ok, 'config': config})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def paytef_get_token(request, project_uuid):
    try:
        ppu = get_or_none(ProjectPaytefUser, project_uuid, "project_uuid")
        config = pay_get_token(ppu)
        return render(request, 'paytef/config.html', {'config': config})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


'''
    Zkteco
'''
def get_person_dic(guest, pzu, code, levels):
    pin_aux = code[-7:]
    pin = "1{}".format(pin_aux) if pin_aux.startswith("0") else pin_aux
    return {
        "accStartTime": guest.check_in.strftime("%Y-%m-%d %H:%M:%S"), #"2025-07-14 12:00:00",
        "accEndTime": guest.check_out.strftime("%Y-%m-%d %H:%M:%S"), #"2025-07-14 12:00:00",
        "accLevelIds": levels,
        #"accLevelIds": zone.code,
        "deptCode": pzu.dep,
        "cardNo": str(reverse_cardkey(code)),
        #"cardNo": str(code),
        "lastName": guest.surname,
        "name": guest.name,
        "pin": pin
        #"pin": code[-7:]
        #"pin": get_random_digits(6) #"202507"                    
    }
 
def send_person_code(pzu, guest, code):
    res = ""
    level = ""
    zone_list = WristbandAccessZoneGuest.objects.filter(guest=guest, code=code)
    if len(zone_list) == 0:
        dic = get_person_dic(guest, pzu, code, "")
    else:
        for ac in zone_list:
            level = "{},{}".format(level, ac.zone.code) if level != "" else ac.zone.code
        dic = get_person_dic(guest, pzu, code, level)
    #print("--1--")
    #print(code)
    #print(dic)
    res += json.dumps(dic)
    res += "\n"
    res += zk_add_person(pzu, dic)
    res += "\n\n"
    return res

@group_required("admins", "projects")
@require_POST
def zkteco_add_persons(request):
    projects = authorized_projects(request.user)
    guest = project_object_or_404(Guest, request.POST.get('obj_id'), projects, project_field='project_id')
    pzu = get_object_or_404(ProjectZktecoUser, project_uuid=guest.project_id)
    try:
        redirect_url = request.POST.get('redirect', '')
        if not url_has_allowed_host_and_scheme(redirect_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            redirect_url = ''
        res = "Guest: {}".format(guest)
        res += "\n\n"

        for b in guest.bands.all():
            res += send_person_code(pzu, guest, b.code)
        for c in guest.cards_for_access(): 
            res += send_person_code(pzu, guest, c.code)

        return render(request, 'zkteco/result.html', {'params': "", 'res': res, 'redirect': redirect_url})
    except Exception:
        logger.error("ZKTeco guest sync failed project_uuid=%s user_id=%s", guest.project_id, request.user.pk)
        return HttpResponse(_('Could not contact ZKTeco.'), status=502)

@group_required("admins", "projects")
@require_POST
def zkteco_add_person_band(request):
    projects = authorized_projects(request.user)
    guest = project_object_or_404(Guest, request.POST.get('obj_id'), projects, project_field='project_id')
    pzu = get_object_or_404(ProjectZktecoUser, project_uuid=guest.project_id)
    code = request.POST.get('band', '')
    if not code or not (guest.bands.filter(code=code).exists() or guest.keycards.filter(code=code).exists()):
        raise Http404
    try:
        res = "Guest: {}".format(guest)
        res += "\n\n"

        res += send_person_code(pzu, guest, code)

        return render(request, 'zkteco/result.html', {'params': "", 'res': res})
    except Exception:
        logger.error("ZKTeco band sync failed project_uuid=%s user_id=%s", guest.project_id, request.user.pk)
        return HttpResponse(_('Could not contact ZKTeco.'), status=502)

#@group_required("admins", "projects")
#def zkteco_add_person(request):
#    try:
#        guest = get_or_none(Guest, get_param(request.GET, "obj_id"))
#        zone = get_or_none(WristbandAccessZone, get_param(request.GET, "zone"))
#        wband = get_param(request.GET, "band")
#        pzu = get_or_none(ProjectZktecoUser, guest.project_id, "project_uuid")
#        res = "Guest: {} --- Zone: {}".format(guest, zone)
#
#        dic = get_person_dic(guest, pzu, wband, zone.code, "")
#        res = zk_add_person(pzu, dic)
#
#        return render(request, 'zkteco/result.html', {'params': dic, 'res': res})
#    except Exception as e:
#        print(e)
#        return render(request, 'error_exception.html', {'exc':show_exc(e)})
#
#@csrf_exempt
##@require_POST
#def zkteco_webhook(request):
#    f = open(os.path.join(settings.BASE_DIR, "zkteco.log"), "a", encoding='utf-8')
#    f.write("\n---------------------------------------")
#    f.write("\n{} - Evento de zkteco".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
#    #f.write("\n{}".format(request.headers))
#    f.write("\nGET: {}".format(request.GET))
#    f.write("\nPOST: {}".format(request.POST))
#    f.write("\nBODY: {}".format(request.body))
#    return HttpResponse("OK", content_type="text/plain")
#

'''
    ROOMRACCOON
'''
from django.contrib.auth import authenticate

def roomraccoon_write_log(xml_body):
    f = open(os.path.join(settings.BASE_DIR, "roomraccoon.log"), "a", encoding='utf-8')
    f.write("\n---------------------------------------")
    f.write("\n{} - Recibida reserva de roomraccoon".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    f.write("\n{}".format(xml_body))

def roomraccoon_manage_webhook(request):
    f = open(os.path.join(settings.BASE_DIR, "roomraccoon.log"), "a", encoding='utf-8')
    f.write("\n[LOG]: CONTENIDO")
    content = roomraccoon_parse_soap_reservation(request.body.decode("utf-8"))
    f.write("\n[LOG]: PROYECTO (HOTEL): {}".format(content["hotel_code"]))
    pru = get_or_none(ProjectRoomraccoonUser, content["hotel_code"], "hotel")
    f.write("\n[LOG]: PROYECTO: {}".format(pru.project_uuid))
    err = roomraccoon_manage_booking(pru, content, f)
    soap_response = roomraccoon_get_soap_response() # Resuesta SOAP
    f.write("\n[LOG]: RESPONSE: {}".format(soap_response))

@csrf_exempt  # SOAP no maneja CSRF tokens
def roomraccoon_get_booking(request):
    if request.method != "POST":
        return HttpResponse("Método no permitido", status=405)

    f = open(os.path.join(settings.BASE_DIR, "roomraccoon.log"), "a", encoding='utf-8')
    f.write("\n[LOG]: ENTRA")

    roomraccoon_write_log(request.body.decode("utf-8"))
    auth_header = roomraccoon_get_soap_header(request.body.decode("utf-8"))

    f.write("\n[LOG]: {}".format(auth_header))
    if auth_header == None:
        return HttpResponse("Credenciales inválidas", status=400)

    f.write("\n[LOG]: VALIDACION")
    user = authenticate(username=auth_header["username"], password=auth_header["password"])
    if user == None:
        response = HttpResponse("No autorizado", status=401)
        response["WWW-Authenticate"] = 'Basic realm="SOAP API"'
        return response

    try:
#        f.write("\n[LOG]: CONTENIDO")
#        content = roomraccoon_parse_soap_reservation(request.body.decode("utf-8"))
#        f.write("\n[LOG]: PROYECTO (HOTEL): {}".format(content["hotel_code"]))
#        pru = get_or_none(ProjectRoomraccoonUser, content["hotel_code"], "hotel")
#        f.write("\n[LOG]: PROYECTO: {}".format(pru.project_uuid))
#        err = roomraccoon_manage_booking(pru, content, f)
#        soap_response = roomraccoon_get_soap_response() # Resuesta SOAP
#        return HttpResponse(soap_response, content_type="text/xml")
        t = threading.Thread(target=roomraccoon_manage_webhook, args=[request], daemon=True)
        t.start()
        return JsonResponse({"status": "OK"}, status=200)
    except Exception as e:
        f.write("\n[LOG]: ERROR: {}".format(str(e)))
        print("❌ Error procesando SOAP:", e)
        return HttpResponse("Error procesando SOAP", status=400)

@group_required("admins")
def roomraccoon_log(request):
    f = open(os.path.join(settings.BASE_DIR, "roomraccoon.log"), "r", encoding='utf-8')
    text = f.read()
    return render(request, 'cron-log.html', {'text': text, 'log_list': archived_log_names('roomraccoon')})

'''
    ACCESS CONTROL
'''
def access_control(request, project, card):
    f = open(os.path.join(settings.BASE_DIR, "access_control.log"), "a", encoding='utf-8')
    f.write("\n---------------------------------------")
    f.write("\n{} - Recibida lectura de tarjeta".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S")))

    try:
        pr = get_or_none(Project, project, "uuid")
        if pr == None:
            f.write("\nError: {}".format(e))
        else:
            f.write("\nProject: {} - Card: {}".format(pr.name, card))
    except Exception as e:
        f.write("\nError: {}".format(e))
    return HttpResponse("")


'''
    TTLOCK
'''
def ttlock_write_log(result):
    f = open(os.path.join(settings.BASE_DIR, "ttlock.log"), "a", encoding='utf-8')
    f.write(result)
    f.close()

@csrf_exempt
def lock_record_callback(request):
    if request.method != "POST":
        return HttpResponse("method not allowed", status=405)

    payload = {}
    try:
        payload = request.POST.dict()
        if not payload and request.content_type == "application/json":
            payload = json.loads(request.body.decode("utf-8"))

        logger.info("TTLock callback recibido: %s", payload)

        notify_type = get_param(payload, "notifyType")
        lock_id = get_param(payload, "lockId")
        lock_mac = get_param(payload, "lockMac")

        # Viene como string JSON
        records_data = payload.get("records", "[]")
        records = json.loads(records_data) if isinstance(records_data, str) else records_data
        if not isinstance(records, list):
            raise ValueError("El campo records de TTLock debe ser una lista")

        #print(f"Lock callback recibido: notifyType={notify_type} lockId={lock_id} lockMac={lock_mac}")
        lock_exists = Lock.objects.filter(uuid=lock_id).exclude(room__in=["", "*"]).exists()
        #ttlock_write_log(json.dumps(records))
        #ttlock_write_log("\n")

        for record in records:
            #ttlock_write_log(json.dumps(record))
            record_type =get_param(record, "recordType")
            success = get_param(record, "success")
            username = get_param(record, "username")
            keyboard_pwd = get_param(record, "keyboardPwd") 
            electric_quantity = get_param(record, "electricQuantity")

            lock_date_ms = get_param(record, "lockDate")
            server_date_ms = get_param(record, "serverDate")

            lock_date = (datetime.fromtimestamp(lock_date_ms / 1000) if lock_date_ms else None)

            server_date = (datetime.fromtimestamp(server_date_ms / 1000) if server_date_ms else None)

            #print(f"Record: record_type={record_type} success={success} username={username} keyboard_pwd={keyboard_pwd} electric_quantity={electric_quantity} lock_date={lock_date} server_date={server_date}")
            if lock_exists and not LockRecord.objects.filter(uuid=lock_id, username=username, keyboard_pwd=keyboard_pwd).exists():
                #ttlock_write_log("\n--> Creando registro\n")
                LockRecord.objects.create(
                    notify_type = notify_type,
                    uuid = lock_id,
                    mac = lock_mac,
                    record_type = record_type,
                    success = success,
                    username = username,
                    keyboard_pwd = keyboard_pwd,
                    electric_quantity = electric_quantity,
                    lock_date = lock_date,
                    server_date = server_date
                )
        # El proveedor exige responder exactamente "success"
        return HttpResponse( "success", content_type="text/plain", status=200,)
    except Exception:
        logger.exception("Error procesando callback de TTLock. Payload: %s", payload)
        return HttpResponse("error", status=500)

'''
    Cron Logs
'''
@group_required("admins")
def cron_log(request):
    f = open(os.path.join(settings.BASE_DIR, "cron.log"), "r", encoding='utf-8')
    text = f.read()
    return render(request, 'cron-log.html', {'text': text, 'log_list': archived_log_names('cron')})

@group_required("admins")
def test_email(request):
    send_email("test", "test", settings.EMAIL_FROM_DEFAULT, ["zebenperez@gmail.com", "soporte@padword.es"])
    return HttpResponse("Ok")
