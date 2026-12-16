import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from urllib.parse import urlencode

from web.models import Project, ProjectUser

from .models import GatewayStatusSnapshot, LockIncident, LockOperationsProjectSettings, LockStatusSnapshot, LockSyncRun
from .services.synchronizer import sync_project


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


@login_required
def dashboard(request):
    configuration = _configuration_for_request(request)
    locks = LockStatusSnapshot.objects.filter(project_uuid=configuration.project_uuid)
    gateways = GatewayStatusSnapshot.objects.filter(project_uuid=configuration.project_uuid)
    incidents = list(LockIncident.objects.filter(
        project_uuid=configuration.project_uuid, status=LockIncident.OPEN
    ))
    for incident in incidents:
        incident.message = _display_sync_message(incident.message)
    last_run = LockSyncRun.objects.filter(project_uuid=configuration.project_uuid).first()
    if last_run:
        last_run.error_message = _display_sync_message(last_run.error_message)

    context = {
        'configuration': configuration,
        'project': Project.objects.filter(uuid=configuration.project_uuid).first(),
        'locks': locks,
        'gateways': gateways,
        'incidents': incidents,
        'low_battery_count': locks.filter(
            battery_level__lte=configuration.battery_low_threshold
        ).count(),
        'gateways_online_count': gateways.filter(is_online=True).count(),
        'gateways_offline_count': gateways.filter(is_online=False).count(),
        'last_run': last_run,
    }
    return render(request, 'lock_operations/dashboard.html', context)


@login_required
@require_POST
def synchronize(request):
    configuration = _configuration_for_request(request)
    run = sync_project(configuration)
    if run.status == LockSyncRun.SUCCESS:
        messages.success(request, 'Estado de cerraduras sincronizado.')
    else:
        messages.error(request, 'No se pudo sincronizar: {}'.format(_display_sync_message(run.error_message)))
    return redirect('{}?{}'.format(
        reverse('lock-operations-dashboard'),
        urlencode({'project_uuid': configuration.project_uuid}),
    ))
