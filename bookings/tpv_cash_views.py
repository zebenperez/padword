import datetime
import logging
from calendar import monthrange
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from padword.decorators import group_required
from padword.commons import get_float, get_int, get_or_none, show_exc
from web.models import Project
from contents.models import PointOfSale

from .models import Cash
from .tpv_lib import get_cash_zeta, update_cash

logger = logging.getLogger(__name__)


def search(project, pos, month):
    kwargs = {'project_uuid': project.uuid}
    if pos is not None:
        kwargs['pos_uuid'] = pos.uuid

    last_day = month.replace(day=monthrange(month.year, month.month)[1])
    bounds = (
        datetime.datetime.combine(month, datetime.time.min),
        datetime.datetime.combine(last_day, datetime.time.max),
    )
    default_zone = timezone.get_default_timezone()
    # Zeta stores the project's business date as a wall time. Equis dates
    # are shown in the project's time zone and need the corresponding UTC bounds.
    zeta_bounds = tuple(timezone.make_aware(bound, default_zone) for bound in bounds)
    equis_bounds = tuple(
        bound if timezone.is_aware(bound) else timezone.make_aware(bound, default_zone)
        for bound in map(project.gmt_date, bounds)
    )
    return Cash.objects.filter(
        Q(zeta=True, date__range=zeta_bounds) | Q(zeta=False, date__range=equis_bounds),
        **kwargs,
    ).order_by('-date', '-pk')


def cash_list_context(request, project, page=1, rows=10, default_pos=None):
    pos = default_pos
    if 's-pos' in request.GET:
        pos = PointOfSale.objects.filter(
            project_uuid=project.uuid, pk=get_int(request.GET['s-pos']),
        ).first()

    current_month = project.local_date(timezone.now()).date().replace(day=1)
    try:
        month = datetime.date.fromisoformat(f"{request.GET.get('s-month', '')}-01")
    except ValueError:
        month = current_month

    rows = get_int(request.GET.get('rows', rows))
    if rows not in (10, 25, 50):
        rows = 10

    paginator = Paginator(search(project, pos, month), rows)
    page_number = max(1, get_int(request.GET.get('page', page)))
    selected_month = month.isoformat()[:7]
    return {
        'pos': pos,
        'selected_month': selected_month,
        'current_month': current_month.isoformat()[:7],
        'cash_list': paginator.get_page(page_number),
        'rows': rows,
        'page_url': 'cash-by-project-page-rows',
        'pagination_query': '?' + urlencode({'s-month': selected_month, 's-pos': pos.pk if pos else ''}),
    }


def render_cash_list(request, project, default_pos=None):
    context = cash_list_context(request, project, default_pos=default_pos)
    return render(request, 'bookings/tpv-cash/index-content.html', context)


@group_required("projects")
def cash_by_project(request, page=1, rows=10):
    try:
        project = get_or_none(Project, request.project_id)
        context = cash_list_context(request, project, page=page, rows=rows)
        context['pos_list'] = PointOfSale.objects.filter(project_uuid=project.uuid)
        return render(request, 'bookings/tpv-cash/index.html', context)
    except Exception as e:
        print (show_exc(e))
        logger.error("[bookings-cash_by_project] {}".format(str(e)))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def cash_search(request):
    try:
        project = get_or_none(Project, request.project_id)
        return render_cash_list(request, project)
    except Exception as e:
        print (show_exc(e))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def cash_new(request):
    try:
        project = get_or_none(Project, request.project_id)
        pos = PointOfSale.objects.get(project_uuid=project.uuid, pk=request.GET['obj_id'])
        ini_cash = get_float(request.GET["ini_cash"].replace(",", "."))

        cash, _ = get_cash_zeta(pos, request.user.username)
        cash.ini_cash = ini_cash
        cash.save()
        return render_cash_list(request, project, default_pos=pos)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'msg': str(e)})


@group_required("projects")
def cash_remove(request):
    try:
        project = get_or_none(Project, request.project_id)
        obj = Cash.objects.get(project_uuid=project.uuid, pk=request.GET['obj_id'])
        pos = obj.pos
        obj.delete()
        return render_cash_list(request, project, default_pos=pos)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'msg': str(e)})

@group_required("projects")
def cash_z(request):
    try:
        project = get_or_none(Project, request.project_id)
        cash = Cash.objects.get(project_uuid=project.uuid, pk=request.GET['obj_id'])
        cash = update_cash(cash, request.user)
        cash.close = True
        cash.close_date = datetime.datetime.now()
        cash.save()
        return render_cash_list(request, project, default_pos=cash.pos)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'msg': str(e)})

@group_required("projects")
def print_z(request, obj_id):
    try:
        cash = get_or_none(Cash, obj_id)
        return render(request, "bookings/tpv-cash/print-z.html", {'obj': cash,})
    except Exception as e:
        return HttpResponse("Error: {}".format(e))

@group_required("admins")
def update_number(request):
    cash_list = Cash.objects.all()
    for c in cash_list:
        if c.date.strftime("%H:%M:%S") == "23:59:59" and c.number == 0:
            c.zeta = True
            c.number = c.id
            c.save()
            print("{} {}".format(c.zeta, c.number))
        elif c.number == 0:
            c.zeta = False
            c.number = c.id
            c.save()
    return HttpResponse("--OK--")

@group_required("admins")
def update_close_date(request):
    cash_list = Cash.objects.all()
    for c in cash_list:
        c.close_date = c.date
        c.save()
    return HttpResponse("--OK--")
