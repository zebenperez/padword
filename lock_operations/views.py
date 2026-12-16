import re
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Exists, F, OrderBy, OuterRef, Value
from django.db.models.functions import Coalesce, Lower, NullIf
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from web.models import Project, ProjectUser

from .models import (
    GatewayStatusSnapshot, LockIncident, LockIncidentRead, LockOperationsProjectSettings,
    LockStatusSnapshot, LockSyncRun,
)
from .services.synchronizer import sync_project


LOCK_SORT_COLUMNS = {
    'name': ('Nombre', 'display_name', 'name'),
    'battery': ('Batería', 'battery_level', 'battery'),
    'gateway': ('Gateway', 'has_gateway', '-gateway'),
}
GATEWAY_SORT_COLUMNS = {
    'name': ('Nombre', 'display_name', 'name'),
    'status': ('Estado', 'is_online', '-status'),
    'locks': ('Cerraduras', 'lock_count', 'locks'),
}


def _is_operator(user):
    return user.is_superuser or user.groups.filter(name__in=['admins', 'project_locks']).exists()


def _configuration_for_request(request):
    project_uuid = request.GET.get('project_uuid', request.POST.get('project_uuid', ''))
    if not _is_operator(request.user):
        project_user = ProjectUser.objects.filter(username=request.user.username).first()
        if project_user is None:
            raise Http404
        project_uuid = project_user.project_uuid
    if not project_uuid or not Project.objects.filter(uuid=project_uuid).exists():
        raise Http404
    configuration = LockOperationsProjectSettings.objects.filter(
        project_uuid=project_uuid, enabled=True
    ).first()
    if configuration is None:
        raise Http404
    return configuration


def _display_sync_message(message):
    message = re.sub(r'\btoken TTLock\b', 'token de dispositivo', message, flags=re.IGNORECASE)
    return re.sub(r'\bTTLock\b', 'Dispositivo', message, flags=re.IGNORECASE)


def _dashboard_query(project_uuid, detail=None, sort='name', gateway_sort='name'):
    params = {'project_uuid': project_uuid}
    if detail:
        params['detail'] = detail
    if sort != 'name':
        params['sort'] = sort
    if gateway_sort != 'name':
        params['gateway_sort'] = gateway_sort
    return urlencode(params)


def _dashboard_url(project_uuid, **view_options):
    return '{}?{}'.format(reverse('lock-operations-dashboard'), _dashboard_query(project_uuid, **view_options))


def _sort_headers(columns, sort, param_name, url):
    headers = []
    for column, (label, _, initial_sort) in columns.items():
        if sort == column:
            order, next_sort = 'ascending', '-' + column
        elif sort == '-' + column:
            order, next_sort = 'descending', column
        else:
            order, next_sort = None, initial_sort
        headers.append({
            'label': label,
            'order': order,
            'url': '{}&{}'.format(url, urlencode({param_name: next_sort})),
        })
    return headers


def _sort_order(columns, sort, id_field):
    column = sort[1:] if sort.startswith('-') else sort
    if column not in columns:
        sort, column = 'name', 'name'
    _, field, _ = columns[column]
    ordering = [OrderBy(F(field), descending=sort.startswith('-'), nulls_last=True)]
    if column != 'name':
        ordering.append('display_name')
    ordering.append(id_field)
    return sort, ordering


@login_required
def dashboard(request):
    configuration = _configuration_for_request(request)
    project_uuid = configuration.project_uuid
    detail = request.GET.get('detail')
    if detail not in ('low-battery', 'online-gateways'):
        detail = None
    show_low_battery = detail == 'low-battery'
    show_online_gateways = detail == 'online-gateways'

    sort, lock_order = _sort_order(
        LOCK_SORT_COLUMNS, request.GET.get('sort', 'name'), 'ttlock_lock_id'
    )
    gateway_sort, gateway_order = _sort_order(
        GATEWAY_SORT_COLUMNS, request.GET.get('gateway_sort', 'name'), 'ttlock_gateway_id'
    )
    locks = list(
        LockStatusSnapshot.objects.filter(project_uuid=project_uuid)
        .annotate(display_name=Lower(Coalesce(NullIf('alias', Value('')), 'name')))
        .order_by(*lock_order)
    )
    gateways = list(
        GatewayStatusSnapshot.objects.filter(project_uuid=project_uuid)
        .annotate(display_name=Lower('name'))
        .order_by(*gateway_order)
    )
    low_battery_locks = [
        lock for lock in locks
        if lock.battery_level is not None and lock.battery_level <= configuration.battery_low_threshold
    ]
    online_gateways = [gateway for gateway in gateways if gateway.is_online]

    read_receipts = LockIncidentRead.objects.filter(incident_id=OuterRef('pk'), user_id=request.user.pk)
    incidents = list(
        LockIncident.objects.filter(project_uuid=project_uuid, status=LockIncident.OPEN)
        .annotate(is_read=Exists(read_receipts))
    )
    for incident in incidents:
        incident.message = _display_sync_message(incident.message)
    last_run = LockSyncRun.objects.filter(project_uuid=project_uuid).first()
    if last_run:
        last_run.error_message = _display_sync_message(last_run.error_message)

    context = {
        'configuration': configuration,
        'project': Project.objects.filter(uuid=project_uuid).first(),
        'dashboard_url': _dashboard_url(project_uuid, sort=sort, gateway_sort=gateway_sort),
        'lock_sort_headers': _sort_headers(
            LOCK_SORT_COLUMNS, sort, 'sort',
            _dashboard_url(project_uuid, detail=detail, gateway_sort=gateway_sort),
        ),
        'gateway_sort_headers': _sort_headers(
            GATEWAY_SORT_COLUMNS, gateway_sort, 'gateway_sort',
            _dashboard_url(project_uuid, detail=detail, sort=sort),
        ),
        'locks': low_battery_locks if show_low_battery else locks,
        'locks_count': len(locks),
        'gateways': online_gateways if show_online_gateways else gateways,
        'gateways_count': len(gateways),
        'incidents': incidents,
        'unread_incident_count': sum(not incident.is_read for incident in incidents),
        'incident_action_query': _dashboard_query(
            project_uuid, detail=detail, sort=sort, gateway_sort=gateway_sort,
        ),
        'low_battery_count': len(low_battery_locks),
        'gateways_online_count': len(online_gateways),
        'has_offline_gateways': any(gateway.is_online is False for gateway in gateways),
        'show_low_battery': show_low_battery,
        'show_online_gateways': show_online_gateways,
        'last_run': last_run,
    }
    return render(request, 'lock_operations/dashboard.html', context)


@login_required
@require_POST
def incident_read(request, incident_id):
    configuration = _configuration_for_request(request)
    incident = get_object_or_404(
        LockIncident, pk=incident_id, project_uuid=configuration.project_uuid, status=LockIncident.OPEN,
    )
    state = request.POST.get('state')
    if state == 'read':
        LockIncidentRead.objects.get_or_create(incident_id=incident.pk, user_id=request.user.pk)
    elif state == 'unread':
        LockIncidentRead.objects.filter(incident_id=incident.pk, user_id=request.user.pk).delete()
    else:
        return HttpResponseBadRequest()

    dashboard_url = _dashboard_url(
        configuration.project_uuid, detail=request.GET.get('detail'),
        sort=request.GET.get('sort', 'name'), gateway_sort=request.GET.get('gateway_sort', 'name'),
    )
    return redirect('{}#notificacion-{}'.format(dashboard_url, incident.pk))


@login_required
@require_POST
def synchronize(request):
    configuration = _configuration_for_request(request)
    run = sync_project(configuration)
    if run.status == LockSyncRun.SUCCESS:
        messages.success(request, 'Estado de cerraduras sincronizado.')
    else:
        messages.error(request, 'No se pudo sincronizar: {}'.format(_display_sync_message(run.error_message)))
    return redirect(_dashboard_url(configuration.project_uuid))
