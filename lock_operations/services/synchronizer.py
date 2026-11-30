import logging

from django.utils import timezone

from web.models import ProjectLockUser

from ..models import (
    GatewayStatusSnapshot,
    LockIncident,
    LockStatusSnapshot,
    LockSyncRun,
)
from .ttlock_client import TTLockReadOnlyClient

logger = logging.getLogger(__name__)


def _set_incident(project_uuid, kind, resource_id, resource_name, message, active):
    incident = LockIncident.objects.filter(
        project_uuid=project_uuid,
        kind=kind,
        resource_id=str(resource_id),
        status=LockIncident.OPEN,
    ).first()
    now = timezone.now()
    if active:
        if incident is None:
            LockIncident.objects.create(
                project_uuid=project_uuid, kind=kind, resource_id=str(resource_id),
                resource_name=resource_name, message=message,
            )
        else:
            incident.resource_name = resource_name
            incident.message = message
            incident.last_detected_at = now
            incident.save(update_fields=['resource_name', 'message', 'last_detected_at'])
    elif incident is not None:
        incident.status = LockIncident.RESOLVED
        incident.resolved_at = now
        incident.save(update_fields=['status', 'resolved_at'])


def sync_project(configuration):
    """Fetch status only; this never changes a TTLock device or its credentials."""
    run = LockSyncRun.objects.create(project_uuid=configuration.project_uuid, status=LockSyncRun.SUCCESS)
    try:
        account = ProjectLockUser.objects.filter(project_uuid=configuration.project_uuid).first()
        client = TTLockReadOnlyClient(account.token if account else '')
        locks = client.list_locks()
        gateways = client.list_gateways()
        observed_at = timezone.now()

        for item in locks:
            lock_id = str(item.get('lockId', ''))
            if not lock_id:
                continue
            battery = item.get('electricQuantity')
            try:
                battery = int(battery) if battery is not None else None
            except (TypeError, ValueError):
                battery = None
            LockStatusSnapshot.objects.update_or_create(
                project_uuid=configuration.project_uuid, ttlock_lock_id=lock_id,
                defaults={
                    'name': item.get('lockName', '') or '',
                    'alias': item.get('lockAlias', '') or '',
                    'battery_level': battery,
                    'has_gateway': bool(item.get('hasGateway')) if item.get('hasGateway') is not None else None,
                    'observed_at': observed_at,
                    'last_error': '',
                },
            )
            _set_incident(
                configuration.project_uuid, LockIncident.LOW_BATTERY, lock_id,
                item.get('lockAlias') or item.get('lockName') or lock_id,
                'Batería al {}%.'.format(battery) if battery is not None else '',
                battery is not None and battery <= configuration.battery_low_threshold,
            )

        for item in gateways:
            gateway_id = str(item.get('gatewayId', ''))
            if not gateway_id:
                continue
            online = item.get('isOnline')
            is_online = bool(int(online)) if str(online) in ('0', '1') else None
            name = item.get('gatewayName', '') or gateway_id
            GatewayStatusSnapshot.objects.update_or_create(
                project_uuid=configuration.project_uuid, ttlock_gateway_id=gateway_id,
                defaults={
                    'name': name, 'mac': item.get('gatewayMac', '') or '',
                    'is_online': is_online, 'lock_count': item.get('lockNum') or 0,
                    'observed_at': observed_at, 'last_error': '',
                },
            )
            _set_incident(
                configuration.project_uuid, LockIncident.GATEWAY_OFFLINE, gateway_id,
                name, 'Gateway desconectado.', is_online is False,
            )

        run.locks_synced = len(locks)
        run.gateways_synced = len(gateways)
        run.finished_at = timezone.now()
        run.save(update_fields=['locks_synced', 'gateways_synced', 'finished_at'])
        _set_incident(
            configuration.project_uuid, LockIncident.SYNC_ERROR, 'project',
            configuration.project_uuid, '', False,
        )
        return run
    except Exception as exc:
        message = str(exc)
        logger.exception('Lock operations sync failed for project %s', configuration.project_uuid)
        run.status = LockSyncRun.ERROR
        run.error_message = message
        run.finished_at = timezone.now()
        run.save(update_fields=['status', 'error_message', 'finished_at'])
        _set_incident(
            configuration.project_uuid, LockIncident.SYNC_ERROR, 'project',
            configuration.project_uuid, 'Error de sincronización: {}'.format(message), True,
        )
        return run
