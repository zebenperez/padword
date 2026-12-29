from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.utils.translation import ugettext_lazy as _ 
from django.views.decorators.http import require_POST

from padword.decorators import group_required
from padword.project_access import active_project, object_or_404
from padword.commons import show_exc, get_or_none, get_param, get_float, get_bool, new_ui_slug, get_items_per_page, get_int
from padword.commons import date_to_utc, date_to_local, translate
from web.models import Project, Waiter
from contents.models import Category, PointOfSale, PaymentType, Table
from guest.models import Guest
from connector.winhotel_lib import send_charge
from connector.models import ProjectWinhotelUser


from .tpv_winhotel_lib import get_food_total, get_drinks_total, get_breakfast_total
from .models import Form, FormInstance, FormInstanceInfo, Status

import csv
import datetime
import logging
logger = logging.getLogger(__name__)

ITEMS_PER_PAGE=get_items_per_page()


'''
    Project users
'''
#def filter_search_guest(name, uuid_project_list):
#    uuid_guests = list(Guest.objects.filter(Q(name__icontains=name) | Q(surname__icontains=name) | Q(email__icontains=name) | Q(mobile__icontains=name) | Q(room=name)).filter(project_id__in = uuid_project_list).values_list('UUID', flat=True))
#    return uuid_guests


def search(project_uuid, ini_date, end_date, name, status, pos, waiter="", table="", payment_type="", s_id=""):
    form = Form.objects.filter(form_type__code="tpv", form_type__project_uuid=project_uuid).first()
    if form is None:
        return FormInstance.objects.none()

    if s_id != "":
        return FormInstance.objects.filter(id=s_id, form_uuid=form.uuid)

    project = form.project

    kwargs = {'form_uuid': form.uuid}
    if ini_date != "":
        sd = ini_date.split("-")
        sd_local = datetime.datetime(int(sd[0]), int(sd[1]), int(sd[2]), 00, 00, 00)
        kwargs["date__gte"] = date_to_utc(sd_local, project.time_zone_name)
    if end_date != "":
        ed = end_date.split("-")
        ed_local = datetime.datetime(int(ed[0]), int(ed[1]), int(ed[2]), 23, 59, 59)
        kwargs["date__lte"] = date_to_utc(ed_local, project.time_zone_name)
    if pos != "":
        kwargs["info__pos"] = pos
    if waiter != "":
        kwargs["guest_name"] = waiter
    if table != "":
        kwargs["table_uuid"] = table
    if payment_type != "":
        kwargs["payment_type_id"] = payment_type
    if name != "":
        #kwargs["guest_uuid__in"] = filter_search_guest(name, [project_uuid])
        #return FormInstance.objects.filter(**kwargs).filter(Q(info__client__icontains=name) | Q(info__client_email__icontains=name) | Q(info__client_mobile__icontains=name) | Q(info__client_room__icontains=name))
        fi_list = FormInstance.objects.filter(**kwargs).filter(Q(info__client__icontains=name) | Q(info__client_email__icontains=name) | Q(info__client_mobile__icontains=name) | Q(info__client_room__icontains=name))
    else:
        fi_list = FormInstance.objects.filter(**kwargs)

    if status != "":
        items = []
        for fi in fi_list:
            if fi.get_status != None and fi.get_status.status.id == get_int(status):
                items.append(fi)
        return items
    else:
        return fi_list
    #return FormInstance.objects.filter(**kwargs)
    #items = FormInstance.objects.filter(**kwargs)
    #return filter_search_status_project(items, status, project_uuid)

def get_orders_project_context(project):
    context = {}
    form = Form.objects.filter(form_type__code="tpv", form_type__project_uuid=project.uuid).first()
    today = datetime.datetime.today()
    ini_date = today + datetime.timedelta(days=-3)
    end_date = today + datetime.timedelta(days=1)
            
    items = search(project.uuid, ini_date.strftime("%Y-%m-%d"), end_date.strftime("%Y-%m-%d"), "", "", "")

    context["project_uuid"] = project.uuid
    context["project_name"] = project.name
    context["ini_date"] = ini_date
    context["end_date"] = end_date
    context["status_list"] = Status.objects.all()
    context["pos_list"] = PointOfSale.objects.filter(project_uuid=project.uuid)
    context["waiter_list"] = Waiter.objects.filter(project_uuid=project.uuid).order_by("username")
    context["table_list"] = Table.objects.filter(point_of_sale__project_uuid=project.uuid).order_by("point_of_sale__name", "order", "name")
    context["payment_type_list"] = PaymentType.objects.filter(forminstance__form_uuid=form.uuid).distinct().order_by("name") if form else PaymentType.objects.none()
    context['items'] = items[0:ITEMS_PER_PAGE]
    context['total_items'] = len(items)
    return context

@group_required("projects")
def orders_search(request):
    try:
        project = get_or_none(Project, request.project_id)
        s_id = get_param(request.GET, "s-id")
        ini_date = get_param(request.GET, "s-ini_date")
        end_date = get_param(request.GET, "s-end_date")
        name = get_param(request.GET, "s-name")
        status = get_param(request.GET, "s-status")
        pos = get_param(request.GET, "s-pos")
        waiter = get_param(request.GET, "s-waiter")
        table = get_param(request.GET, "s-table")
        payment_type = get_param(request.GET, "s-payment_type")

        items = search(project.uuid, ini_date, end_date, name, status, pos, waiter, table, payment_type, s_id)

        context={'total_items': len(items), 'items': items[0:ITEMS_PER_PAGE], 'status': status, 'index': ITEMS_PER_PAGE}
        return render(request, "bookings/tpv-orders/order-list.html", context)
    except Exception as e:
        print (show_exc(e))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def orders_export_csv(request):
    try:
        project = get_or_none(Project, request.project_id)
        s_id = get_param(request.GET, "s-id")
        ini_date = get_param(request.GET, "s-ini_date")
        end_date = get_param(request.GET, "s-end_date")
        name = get_param(request.GET, "s-name")
        status = get_param(request.GET, "s-status")
        pos = get_param(request.GET, "s-pos")
        waiter = get_param(request.GET, "s-waiter")
        table = get_param(request.GET, "s-table")
        payment_type = get_param(request.GET, "s-payment_type")

        items = search(project.uuid, ini_date, end_date, name, status, pos, waiter, table, payment_type, s_id)
        response = HttpResponse(
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=tpv_orders_{}.csv".format(datetime.date.today().isoformat())},
        )
        response.write("\ufeff")
        writer = csv.writer(response, delimiter=";")
        writer.writerow([
            _("Ticket"), _("Date"), _("Guest"), _("Phone"), _("Email"), _("Room"),
            _("Band"), _("Point of sale"), _("Table"), _("Status"), _("Payment Type"),
            _("Description"), _("Amount"), _("Currency"),
        ])

        for item in items:
            details = item.details
            current_status = item.get_status.status if item.get_status is not None else None
            payment_type = item.payment_type
            ticket_date = date_to_local(item.date, project.time_zone_name).strftime("%d/%m/%Y %H:%M:%S")
            writer.writerow([
                "{} ({})".format(item.id, item.get_index),
                ticket_date,
                details.client if details is not None else "",
                details.client_mobile if details is not None else "",
                details.client_email if details is not None else "",
                details.client_room if details is not None else "",
                details.band if details is not None else "",
                details.pos if details is not None else "",
                details.table if details is not None else "",
                translate(request, current_status.name) if current_status is not None else "",
                translate(request, payment_type.name) if payment_type is not None else "",
                details.desc if details is not None else "",
                "{:.2f}".format(item.get_total_total),
                item.currency,
            ])
        return response
    except Exception as e:
        logger.error("[bookings-orders_export_csv] {}".format(str(e)))
        return HttpResponse("Error: {}".format(e), status=500)

@group_required("projects")
def orders_page(request):
    try:
        project = get_or_none(Project, request.project_id)
        form = get_param(request.GET, "s-form")
        ini_date = get_param(request.GET, "s-ini_date")
        end_date = get_param(request.GET, "s-end_date")
        name = get_param(request.GET, "s-name")
        status = get_param(request.GET, "s-status")
        pos = get_param(request.GET, "s-pos")
        waiter = get_param(request.GET, "s-waiter")
        table = get_param(request.GET, "s-table")
        payment_type = get_param(request.GET, "s-payment_type")
        page = get_param(request.GET, "page", "0")
        ini = int(page)*ITEMS_PER_PAGE
        end = ini+ITEMS_PER_PAGE

        items = search(project.uuid, ini_date, end_date, name, status, pos, waiter, table, payment_type)
        #items = search(project.uuid, form, ini_date, end_date, name, status)

        context={'total_items': len(items), 'items': items[ini:end], 'status': status, 'index': end}
        return render(request, "bookings/tpv-orders/order-page.html", context)
    except Exception as e:
        print (show_exc(e))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


@group_required("projects")
def orders_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        context = get_orders_project_context(project)
        context['index'] = ITEMS_PER_PAGE
        context['active'] = "orders_tpv" 
        return render (request, "bookings/tpv-orders/orders.html", context)
    except Exception as e:
        print (show_exc(e))
        logger.error("[bookings-orders_by_project] {}".format(str(e)))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

def get_active_project_order(request, order_id):
    project = active_project(request)
    category_ids = Category.objects.filter(project_uuid=project.uuid).values('uuid')
    form_ids = Form.objects.filter(
        form_type__code='tpv', form_type__project_uuid=project.uuid, category__in=category_ids,
    ).values('uuid')
    return object_or_404(FormInstance, order_id, form_uuid__in=form_ids)


@group_required("projects")
def order_view(request):
    fi = get_active_project_order(request, request.GET.get('obj_id'))
    try:
        return render(request, 'bookings/tpv-orders/view-order.html', {'fi': fi, 'index': "0"})
    except Exception as e:
        logger.error("[bookings-order_view] {}".format(str(e)))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
@require_POST
def order_send_charges(request):
    fi = get_active_project_order(request, request.POST.get('obj_id'))
    try:
        pwu = get_or_none(ProjectWinhotelUser, fi.form.project.uuid, "project_uuid")
        factor = -1 if get_float(fi.amount.replace(",", ".")) < 0 else 1
        send_charges(pwu, fi, fi.band, fi.pos, factor)
        msg = "Ticket enviado correctamente"
    except Exception as e:
        msg = "Error: {}".format(e)
        #logger.error("[bookings-order_view] {}".format(str(e)))
        #return render(request, 'error_exception.html', {'exc':show_exc(e)})
    return render(request, 'bookings/tpv-orders/send-charges.html', {'msg': msg,})

def send_charges(pwu, fi, band, pos, factor):
    booking_code = band.guest.ext_id
    room_code = band.guest.room
    contact_name = "{} {}".format(band.guest.name, band.guest.surname)
    contact_id = band.guest.ext_id
    has_credit = "true"
    limit_credit = 0
    #source
    s_drink = pos.code1
    s_food = pos.code2
    s_break = pos.code3
    #source_document
    sd_drink = "Cargo Ticket Nº- {} del TPV {} (Bebidas)".format(fi.id, pos.name)
    sd_food = "Cargo Ticket Nº- {} del TPV {} (Comidas)".format(fi.id, pos.name)
    sd_break = "Cargo Ticket Nº- {} del TPV {} (Desayunos)".format(fi.id, pos.name)
    date = fi.date.strftime("%Y-%m-%dT%H:%M:%S")
    #total_amount
    ta_drink = get_drinks_total(fi, band)
    ta_food = get_food_total(fi, band)
    ta_break = get_breakfast_total(fi, band)
    cash_code = ""

    if ta_drink != None:
        send_charge(pwu,booking_code,room_code,contact_name,contact_id,has_credit,limit_credit,s_drink,sd_drink,date,ta_drink*factor,cash_code)
    if ta_food != None:
        send_charge(pwu,booking_code,room_code,contact_name,contact_id,has_credit,limit_credit,s_food,sd_food,date,ta_food*factor,cash_code)
    if ta_break != None:
        send_charge(pwu,booking_code,room_code,contact_name,contact_id,has_credit,limit_credit,s_break,sd_break,date,ta_break*factor,cash_code)

