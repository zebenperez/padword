import hmac
import json
from contextlib import nullcontext
from datetime import timedelta
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import requests
from django.test import TestCase, override_settings
from django.utils import timezone

from guest.lock_tasks_jobs import deliver_result, process_lock_tasks, queue_lock_tasks, run_lock_tasks_job
from guest.models import BackgroundJob


@override_settings(
    PADWORD_LOCK_TASKS_WEBHOOK_URL='https://integrations.example.test/api/internal/locks/results/',
    PADWORD_LOCK_TASKS_WEBHOOK_SECRET='lock-result-secret',
)
class LockTasksWorkerTests(TestCase):
    def setUp(self):
        self.request_id = uuid4()
        queue_lock_tasks('project-a', 'api-cerraduras-á', self.request_id, str(self.request_id))
        self.job = BackgroundJob.objects.get(request_id=self.request_id)

    def complete_job(self):
        with patch('connector.cron.locks_tasks_schedule', return_value={'processed': 3, 'failed': 1}) as schedule:
            with patch('guest.lock_tasks_jobs.monotonic_ns', side_effect=[1_000_000_000, 18_500_000_000]):
                run_lock_tasks_job(self.job)
            run_lock_tasks_job(self.job)
        schedule.assert_called_once_with('project-a', task_report=[])
        self.job.refresh_from_db()

    def test_sends_persisted_result_as_signed_utf8_bytes(self):
        self.complete_job()
        expected = {
            'request_id': str(self.request_id), 'api_user': 'api-cerraduras-á', 'status': 'completed',
            'processed': 3, 'failed': 1, 'duration_ms': 17500,
        }

        def verify_post(url, *, data, headers, **options):
            saved = BackgroundJob.objects.get(pk=self.job.pk)
            self.assertEqual(saved.result, expected)
            self.assertEqual(url, 'https://integrations.example.test/api/internal/locks/results/')
            self.assertEqual(data, saved.webhook_body.encode('utf-8'))
            self.assertEqual(json.loads(data), expected)
            self.assertIn('á'.encode('utf-8'), data)
            self.assertEqual(headers['Content-Type'], 'application/json')
            timestamp = headers['X-Padword-Timestamp']
            self.assertLessEqual(abs(int(timestamp) - timezone.now().timestamp()), 300)
            signature = hmac.new(b'lock-result-secret', timestamp.encode('ascii') + b'.' + data, 'sha256')
            self.assertEqual(headers['X-Padword-Signature'], signature.hexdigest())
            self.assertFalse(options['allow_redirects'])
            return nullcontext(SimpleNamespace(status_code=204))

        with patch('guest.lock_tasks_jobs.requests.post', side_effect=verify_post) as post:
            deliver_result(self.job)
        post.assert_called_once()
        self.job.refresh_from_db()
        self.assertIsNotNone(self.job.webhook_delivered_at)
        self.assertIsNone(self.job.webhook_next_attempt_at)

    def test_retries_connection_errors_timeouts_and_transient_http_responses(self):
        self.complete_job()
        attempt_at = timezone.now()
        with patch('guest.lock_tasks_jobs.requests.post') as post:
            for outcome in (requests.ConnectionError(), requests.Timeout(), 408, 429, 500, 503, 204):
                with self.subTest(outcome=outcome):
                    post.side_effect = outcome if isinstance(outcome, Exception) else None
                    post.return_value.__enter__.return_value.status_code = outcome
                    with patch('guest.lock_tasks_jobs.timezone.now', return_value=attempt_at):
                        deliver_result(self.job)
                    self.job.refresh_from_db()
                    if outcome != 204:
                        self.assertIsNone(self.job.webhook_delivered_at)
                        self.assertGreater(self.job.webhook_next_attempt_at, attempt_at)
                        attempt_at = self.job.webhook_next_attempt_at

        self.assertEqual(self.job.webhook_attempts, 7)
        self.assertEqual(self.job.webhook_delivered_at, attempt_at)
        self.assertIsNone(self.job.webhook_next_attempt_at)
        attempts = [call.kwargs for call in post.call_args_list]
        self.assertEqual({call['data'] for call in attempts}, {self.job.webhook_body.encode('utf-8')})
        self.assertEqual(len({call['headers']['X-Padword-Timestamp'] for call in attempts}), len(attempts))
        self.assertEqual(len({call['headers']['X-Padword-Signature'] for call in attempts}), len(attempts))

    def test_long_report_fits_in_the_webhook_body(self):
        def schedule(project_uuid, *, task_report):
            task_report.extend([f'Cerradura {index} á🔒\\"' for index in range(500)])
            return {'processed': 1, 'failed': 0}

        with patch('connector.cron.locks_tasks_schedule', side_effect=schedule):
            run_lock_tasks_job(self.job)
        self.job.refresh_from_db()
        self.assertIn('Cerradura 0', self.job.result['report'])
        self.assertIn('El informe se ha abreviado', self.job.result['report'])
        self.assertLessEqual(len(self.job.webhook_body.encode('utf-8')), 4096)

    def test_other_http_responses_do_not_confirm_or_schedule_another_attempt(self):
        self.complete_job()
        with patch('guest.lock_tasks_jobs.requests.post') as post:
            post.return_value.__enter__.return_value.status_code = 200
            deliver_result(self.job)
        self.job.refresh_from_db()
        self.assertIsNone(self.job.webhook_delivered_at)
        self.assertIsNone(self.job.webhook_next_attempt_at)

    def test_worker_consumes_pending_work_and_delivers_the_result(self):
        stop = Event()

        def confirm(*args, **kwargs):
            stop.set()
            return nullcontext(SimpleNamespace(status_code=204))

        with patch('guest.lock_tasks_jobs.close_old_connections'):
            with patch('connector.cron.locks_tasks_schedule', return_value={'processed': 0, 'failed': 0}) as schedule:
                with patch('guest.lock_tasks_jobs.requests.post', side_effect=confirm) as post:
                    process_lock_tasks(stop)

        schedule.assert_called_once_with('project-a', task_report=[])
        post.assert_called_once()
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, BackgroundJob.STATUS_SUCCESS)
        self.assertNotIn('report', self.job.result)
        self.assertIsNotNone(self.job.webhook_delivered_at)

    def test_execution_without_valid_counters_persists_failed_result(self):
        with patch('connector.cron.locks_tasks_schedule', return_value={'processed': 1, 'failed': 2}):
            run_lock_tasks_job(self.job)
        self.job.refresh_from_db()
        self.assert_failed_result('Padword devolvió recuentos de tareas que no son válidos.')

    def test_execution_exception_persists_failed_result(self):
        with patch('connector.cron.locks_tasks_schedule', side_effect=RuntimeError('test interruption')):
            run_lock_tasks_job(self.job)
        self.job.refresh_from_db()
        self.assert_failed_result('Se interrumpió la ejecución de las tareas en Padword.')

    def test_worker_recovers_an_interrupted_execution_without_replaying_it(self):
        BackgroundJob.objects.filter(pk=self.job.pk).update(
            status=BackgroundJob.STATUS_RUNNING, started_at=timezone.now() - timedelta(seconds=2), attempts=1,
        )
        stop = Event()
        with patch('guest.lock_tasks_jobs.deliver_result', side_effect=lambda job: stop.set()) as deliver:
            with patch('guest.lock_tasks_jobs.close_old_connections'), patch('connector.cron.locks_tasks_schedule') as schedule:
                process_lock_tasks(stop)
        schedule.assert_not_called()
        deliver.assert_called_once()
        self.job.refresh_from_db()
        self.assert_failed_result('El proceso de Padword se detuvo durante la ejecución de las tareas.')
        self.assertGreaterEqual(self.job.result['duration_ms'], 2000)
        self.assertEqual(self.job.attempts, 1)

    def assert_failed_result(self, report):
        self.assertEqual(self.job.status, BackgroundJob.STATUS_ERROR)
        self.assertEqual(json.loads(self.job.webhook_body), self.job.result)
        self.assertEqual(self.job.result, {
            'request_id': str(self.request_id), 'api_user': 'api-cerraduras-á', 'status': 'failed',
            'duration_ms': self.job.result['duration_ms'], 'report': report,
        })
        self.assertIs(type(self.job.result['duration_ms']), int)
        self.assertGreaterEqual(self.job.result['duration_ms'], 0)
