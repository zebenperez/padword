from django import forms
from django.contrib import admin

from .models import (
    GatewayStatusSnapshot,
    LockIncident,
    LockOperationsProjectSettings,
    LockStatusSnapshot,
    LockSyncRun,
)


@admin.register(LockOperationsProjectSettings)
class LockOperationsProjectSettingsAdmin(admin.ModelAdmin):
    list_display = ('project_uuid', 'enabled', 'battery_low_threshold', 'sync_interval_minutes', 'updated_at')
    list_filter = ('enabled',)
    search_fields = ('project_uuid',)


class LockStatusSnapshotForm(forms.ModelForm):
    class Meta:
        model = LockStatusSnapshot
        fields = '__all__'
        labels = {'ttlock_lock_id': 'ID del dispositivo (cerradura)'}


@admin.register(LockStatusSnapshot)
class LockStatusSnapshotAdmin(admin.ModelAdmin):
    form = LockStatusSnapshotForm
    list_display = ('alias', 'name', 'project_uuid', 'battery_level', 'has_gateway', 'observed_at')
    list_filter = ('has_gateway', 'project_uuid')
    search_fields = ('alias', 'name', 'ttlock_lock_id')


class GatewayStatusSnapshotForm(forms.ModelForm):
    class Meta:
        model = GatewayStatusSnapshot
        fields = '__all__'
        labels = {'ttlock_gateway_id': 'ID del dispositivo (gateway)'}


@admin.register(GatewayStatusSnapshot)
class GatewayStatusSnapshotAdmin(admin.ModelAdmin):
    form = GatewayStatusSnapshotForm
    list_display = ('name', 'project_uuid', 'is_online', 'lock_count', 'observed_at')
    list_filter = ('is_online', 'project_uuid')


@admin.register(LockIncident)
class LockIncidentAdmin(admin.ModelAdmin):
    list_display = ('kind', 'resource_name', 'project_uuid', 'status', 'last_detected_at')
    list_filter = ('kind', 'status', 'project_uuid')


@admin.register(LockSyncRun)
class LockSyncRunAdmin(admin.ModelAdmin):
    list_display = ('project_uuid', 'status', 'locks_synced', 'gateways_synced', 'started_at')
    list_filter = ('status', 'project_uuid')
