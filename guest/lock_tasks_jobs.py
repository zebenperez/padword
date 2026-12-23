import hmac
import json
import logging
from datetime import timedelta
from time import monotonic_ns

import requests
from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from guest.background_jobs import claim_background_job
from guest.models import BackgroundJob


logger = logging.getLogger('padword.lock_tasks_jobs')


def queue_lock_tasks(project_uuid, username, request_id, request_id_text):
    job, _ = BackgroundJob.objects.get_or_create(
        project_uuid=project_uuid,
        request_id=request_id,
        defaults={
            'job_type': BackgroundJob.TYPE_LOCK_TASKS,
            'username': username,
            'params': {'request_id': request_id_text},
        },
    )
    return job.params['request_id']


def format_lock_tasks_report(lines):
    # Leave room for the execution metadata within the receiver's 4096-byte limit.
    remaining = 2500
    report = []
    for line in lines:
        line = line.replace('\0', '')
        remaining -= len(json.dumps(line, ensure_ascii=False).encode('utf-8'))
        if remaining < 0:
            report.append('El informe se ha abreviado. Consulta el registro de Paddev para ver el resto.')
            break
        report.append(line)
    return '\n'.join(report)


def save_result(job, duration_ms, counts=None, *, report=None):
    job.result = {
        'request_id': job.params['request_id'],
        'api_user': job.username,
        'status': 'completed' if counts is not None else 'failed',
        'duration_ms': duration_ms,
    }
    if counts is not None:
        job.result.update(counts)
    if report:
        job.result['report'] = format_lock_tasks_report(report)
    job.status = BackgroundJob.STATUS_SUCCESS if counts is not None else BackgroundJob.STATUS_ERROR
    job.finished_at = timezone.now()
    # Keep the exact serialization for delivery attempts across process restarts.
    job.webhook_body = json.dumps(job.result, separators=(',', ':'), ensure_ascii=False)
    job.webhook_next_attempt_at = job.finished_at
    job.save(update_fields=[
        'result', 'status', 'finished_at', 'error_message', 'webhook_body',
        'webhook_next_attempt_at', 'updated_at',
    ])


def run_lock_tasks_job(job):
    from connector.cron import locks_tasks_schedule
    from web.models import Project

    job, claimed = claim_background_job(job)
    if not claimed:
        return

    started = monotonic_ns()
    counts = None
    report = []
    try:
        result = locks_tasks_schedule(job.project_uuid, task_report=report)
    except Exception as exc:
        duration_ms = (monotonic_ns() - started) // 1_000_000
        logger.exception('Lock tasks job %s failed', job.pk)
        job.error_message = 'Lock task execution did not return counters.'
        reason = 'El proyecto ya no existe en Padword.' if isinstance(exc, Project.DoesNotExist) else (
            'Se interrumpió la ejecución de las tareas en Padword.'
        )
        report.insert(0, reason)
    else:
        duration_ms = (monotonic_ns() - started) // 1_000_000
        if isinstance(result, dict):
            processed, failed = result.get('processed'), result.get('failed')
            if type(processed) is int and type(failed) is int and 0 <= failed <= processed:
                counts = {'processed': processed, 'failed': failed}
        if counts is None:
            logger.error('Lock tasks job %s returned invalid counters', job.pk)
            job.error_message = 'Lock task execution returned invalid counters.'
            report.insert(0, 'Padword devolvió recuentos de tareas que no son válidos.')
    save_result(job, duration_ms, counts, report=report)


def deliver_result(job):
    # Schedule the next attempt before sending so a crash leaves a retry due.
    retry_delay = min(300, 5 * 2 ** min(job.webhook_attempts, 6))
    job.webhook_attempts += 1
    job.webhook_next_attempt_at = timezone.now() + timedelta(seconds=retry_delay)
    job.save(update_fields=['webhook_attempts', 'webhook_next_attempt_at', 'updated_at'])

    body = job.webhook_body.encode('utf-8')
    timestamp = str(int(timezone.now().timestamp()))
    signature = hmac.new(
        settings.PADWORD_LOCK_TASKS_WEBHOOK_SECRET.encode('utf-8'),
        timestamp.encode('ascii') + b'.' + body,
        'sha256',
    ).hexdigest()
    headers = {
        'Content-Type': 'application/json',
        'X-Padword-Timestamp': timestamp,
        'X-Padword-Signature': signature,
    }
    try:
        with requests.post(
            settings.PADWORD_LOCK_TASKS_WEBHOOK_URL, data=body, headers=headers,
            timeout=(5, 10), allow_redirects=False, stream=True,
        ) as response:
            status_code = response.status_code
    except (requests.ConnectionError, requests.Timeout):
        logger.warning('Lock tasks webhook for job %s could not connect or timed out', job.pk)
        return
    except requests.RequestException as exc:
        logger.error('Lock tasks webhook for job %s failed: %s', job.pk, type(exc).__name__)
    else:
        if status_code == 204:
            job.webhook_delivered_at = timezone.now()
            logger.info('Lock tasks webhook confirmed for job %s', job.pk)
        else:
            logger.warning('Lock tasks webhook for job %s returned HTTP %s', job.pk, status_code)
            if status_code in (408, 429) or 500 <= status_code < 600:
                return

    job.webhook_next_attempt_at = None
    job.save(update_fields=['webhook_delivered_at', 'webhook_next_attempt_at', 'updated_at'])


def process_lock_tasks(stop):
    jobs = BackgroundJob.objects.filter(job_type=BackgroundJob.TYPE_LOCK_TASKS)
    # The worker holds the process lock, so any running job belongs to a stopped worker.
    for job in jobs.filter(status=BackgroundJob.STATUS_RUNNING).iterator():
        elapsed = timezone.now() - job.started_at
        job.error_message = 'Lock task worker stopped during execution.'
        save_result(
            job, max(0, elapsed // timedelta(milliseconds=1)),
            report=['El proceso de Padword se detuvo durante la ejecución de las tareas.'],
        )

    while not stop.is_set():
        close_old_connections()
        job = jobs.filter(webhook_next_attempt_at__lte=timezone.now()).order_by('webhook_next_attempt_at', 'pk').first()
        if job is not None:
            deliver_result(job)

        pending = jobs.filter(status=BackgroundJob.STATUS_PENDING).order_by('created_at', 'pk').first()
        if pending is not None and not stop.is_set():
            run_lock_tasks_job(pending)

        if job is None and pending is None:
            stop.wait(1)
