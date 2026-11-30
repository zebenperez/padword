import logging
from datetime import timedelta

from django.utils import timezone

from .models import LockOperationsProjectSettings, LockSyncRun
from .services.synchronizer import sync_project

logger = logging.getLogger(__name__)


def sync_enabled_projects():
    """Cron entry point. Only explicitly enabled projects are queried."""
    for configuration in LockOperationsProjectSettings.objects.filter(enabled=True):
        last_run = LockSyncRun.objects.filter(
            project_uuid=configuration.project_uuid
        ).first()
        if last_run and last_run.started_at >= timezone.now() - timedelta(
            minutes=configuration.sync_interval_minutes
        ):
            continue
        sync_project(configuration)
