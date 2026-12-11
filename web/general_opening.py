import logging
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import router, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from guest.models import BackgroundJob

from .lock_lib import ShLock
from .models import ProjectGeneralOpening, ProjectUser
from .models_lock import Lock
from .ttlock import UNLOCK_TIMEOUT_SECONDS


logger = logging.getLogger(__name__)
START_TIMEOUT_SECONDS = 30


def queue_general_opening(project, username):
    opening_db = router.db_for_write(ProjectGeneralOpening)
    jobs_db = router.db_for_write(BackgroundJob)
    with transaction.atomic(using=opening_db), transaction.atomic(using=jobs_db):
        opening = ProjectGeneralOpening.objects.select_for_update().filter(
            project=project, show_open_all_button=True,
        ).first()
        if opening is None:
            raise ValidationError(_('La apertura general está desactivada para este proyecto.'))

        lock_ids = list(Lock.objects.filter(project_uuid=project.uuid, private=False)
                        .order_by('uuid').values_list('uuid', flat=True).distinct())
        if not lock_ids:
            raise ValidationError(_('No hay cerraduras disponibles para la apertura general.'))

        active_jobs = BackgroundJob.objects.filter(
            job_type=BackgroundJob.TYPE_GENERAL_OPENING, project_uuid=project.uuid,
            status__in=(BackgroundJob.STATUS_PENDING, BackgroundJob.STATUS_RUNNING),
        )
        running_or_queued = list(active_jobs.select_for_update())
        now = timezone.now()
        for job in running_or_queued:
            if job.status == BackgroundJob.STATUS_PENDING:
                expires_at = job.created_at.timestamp() + START_TIMEOUT_SECONDS
            else:
                expires_at = job.params['expires_at']
            if now.timestamp() < expires_at:
                raise ValidationError(_('Ya hay una apertura general en curso para este proyecto.'))
            active_jobs.filter(pk=job.pk, status=job.status).update(
                status=BackgroundJob.STATUS_ERROR, finished_at=now,
                error_message=_('La tarea de apertura general superó su tiempo de ejecución.'),
            )

        rounds = opening.unlock_repetitions
        interval = opening.unlock_interval_seconds
        # Allow both the connection and response timeout for each TTLock command.
        command_time = rounds * len(lock_ids) * UNLOCK_TIMEOUT_SECONDS * 2
        runtime = START_TIMEOUT_SECONDS + command_time + (rounds - 1) * interval
        job = BackgroundJob.objects.create(
            job_type=BackgroundJob.TYPE_GENERAL_OPENING, project_uuid=project.uuid, username=username,
            params={'lock_ids': lock_ids, 'rounds': rounds, 'interval': interval, 'expires_at': now.timestamp() + runtime},
        )

    python = Path(getattr(settings, 'SYSPATH', Path(sys.prefix) / 'bin')) / 'python'
    try:
        process = subprocess.Popen(
            [str(python), '-B', str(Path(settings.BASE_DIR) / 'manage.py'),
             'process_background_jobs', '--job-id', str(job.pk)],
            cwd=settings.BASE_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )
    except OSError:
        logger.exception('Could not start general opening job %s', job.id)
        BackgroundJob.objects.filter(pk=job.pk, status=BackgroundJob.STATUS_PENDING).update(
            status=BackgroundJob.STATUS_ERROR, finished_at=timezone.now(),
            error_message=_('No se pudo iniciar la tarea de apertura general.'),
        )
        raise ValidationError(_('No se pudo iniciar la apertura general.'))
    Thread(target=process.wait, daemon=True).start()
    return job


def run_general_opening(job):
    if job.started_at - job.created_at >= timedelta(seconds=START_TIMEOUT_SECONDS):
        raise RuntimeError(_('La solicitud caducó antes de empezar.'))

    requested_ids = job.params['lock_ids']
    rounds = job.params['rounds']
    interval = job.params['interval']
    result = {'sent': 0, 'succeeded': 0, 'failed': 0}

    for round_index in range(rounds):
        start = monotonic()
        opening = ProjectGeneralOpening.objects.select_related('project').filter(
            project__uuid=job.project_uuid, show_open_all_button=True,
        ).first()
        user_can_open = (
            ProjectUser.objects.filter(username=job.username, project_uuid=job.project_uuid).exists()
            and User.objects.filter(username=job.username, is_active=True).filter(
                Q(groups__name='projects') | Q(is_superuser=True),
            ).exists()
        )
        if opening is None or not user_can_open:
            raise RuntimeError(_('La apertura general se ha desactivado o el usuario ha perdido el acceso.'))
        token = opening.project.lock_access_token
        if not token:
            raise RuntimeError(_('El proyecto no dispone de una cuenta TTLock configurada.'))

        lock_ids = list(Lock.objects.filter(project_uuid=job.project_uuid, private=False, uuid__in=requested_ids)
                        .order_by('uuid').values_list('uuid', flat=True).distinct())
        if not lock_ids:
            raise RuntimeError(_('No quedan cerraduras disponibles para la apertura general.'))
        client = ShLock(token)
        for lock_id in lock_ids:
            if timezone.now().timestamp() >= job.params['expires_at']:
                raise RuntimeError(_('La tarea de apertura general superó su tiempo de ejecución.'))
            result['sent'] += 1
            if client.open_lock_by_id(lock_id) is True:
                result['succeeded'] += 1
            else:
                result['failed'] += 1

        if round_index + 1 < rounds:
            sleep(max(0, interval - (monotonic() - start)))

    return result
