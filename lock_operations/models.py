from django.conf import settings
from django.db import models
from django.utils import timezone


class LockOperationsProjectSettings(models.Model):
    """Opt-in configuration; credentials remain owned by web.ProjectLockUser."""

    project_uuid = models.CharField(max_length=255, unique=True)
    enabled = models.BooleanField(default=False)
    battery_low_threshold = models.PositiveSmallIntegerField(default=20)
    sync_interval_minutes = models.PositiveSmallIntegerField(default=15)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuración de operaciones de cerraduras'
        verbose_name_plural = 'Configuraciones de operaciones de cerraduras'

    def __str__(self):
        return self.project_uuid


class LockStatusSnapshot(models.Model):
    project_uuid = models.CharField(max_length=255, db_index=True)
    ttlock_lock_id = models.CharField(max_length=64)
    name = models.CharField(max_length=255, blank=True, default='')
    alias = models.CharField(max_length=255, blank=True, default='')
    battery_level = models.PositiveSmallIntegerField(null=True, blank=True)
    has_gateway = models.BooleanField(null=True, blank=True)
    observed_at = models.DateTimeField(default=timezone.now)
    last_error = models.TextField(blank=True, default='')

    class Meta:
        unique_together = [('project_uuid', 'ttlock_lock_id')]
        ordering = ['name', 'alias', 'ttlock_lock_id']

    def __str__(self):
        return '{} ({})'.format(self.alias or self.name or self.ttlock_lock_id, self.project_uuid)


class GatewayStatusSnapshot(models.Model):
    project_uuid = models.CharField(max_length=255, db_index=True)
    ttlock_gateway_id = models.CharField(max_length=64)
    name = models.CharField(max_length=255, blank=True, default='')
    mac = models.CharField(max_length=64, blank=True, default='')
    is_online = models.BooleanField(null=True, blank=True)
    lock_count = models.PositiveIntegerField(default=0)
    observed_at = models.DateTimeField(default=timezone.now)
    last_error = models.TextField(blank=True, default='')

    class Meta:
        unique_together = [('project_uuid', 'ttlock_gateway_id')]
        ordering = ['name', 'ttlock_gateway_id']

    def __str__(self):
        return '{} ({})'.format(self.name or self.ttlock_gateway_id, self.project_uuid)


class LockIncident(models.Model):
    LOW_BATTERY = 'low_battery'
    GATEWAY_OFFLINE = 'gateway_offline'
    SYNC_ERROR = 'sync_error'
    KIND_CHOICES = [
        (LOW_BATTERY, 'Batería baja'),
        (GATEWAY_OFFLINE, 'Gateway desconectado'),
        (SYNC_ERROR, 'Error de sincronización'),
    ]
    OPEN = 'open'
    RESOLVED = 'resolved'
    STATUS_CHOICES = [(OPEN, 'Abierta'), (RESOLVED, 'Resuelta')]

    project_uuid = models.CharField(max_length=255, db_index=True)
    kind = models.CharField(max_length=32, choices=KIND_CHOICES)
    resource_id = models.CharField(max_length=64, blank=True, default='')
    resource_name = models.CharField(max_length=255, blank=True, default='')
    message = models.TextField(blank=True, default='')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=OPEN)
    first_detected_at = models.DateTimeField(default=timezone.now)
    last_detected_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['status', '-last_detected_at']

    def __str__(self):
        return '{}: {}'.format(self.get_kind_display(), self.resource_name or self.resource_id)


class LockIncidentRead(models.Model):
    incident = models.ForeignKey(LockIncident, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('user', 'incident'), name='lock_incident_read_user_unique'),
        ]


class LockSyncRun(models.Model):
    SUCCESS = 'success'
    ERROR = 'error'
    STATUS_CHOICES = [(SUCCESS, 'Correcta'), (ERROR, 'Error')]

    project_uuid = models.CharField(max_length=255, db_index=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES)
    locks_synced = models.PositiveIntegerField(default=0)
    gateways_synced = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True, default='')
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-started_at']
