import signal
from concurrent.futures import ThreadPoolExecutor
from fcntl import LOCK_EX, LOCK_NB, flock
from threading import Event

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from guest.lock_tasks_jobs import process_lock_tasks


class Command(BaseCommand):
    help = 'Run the lock task and webhook queue in a background thread.'

    def handle(self, *args, **options):
        if not settings.PADWORD_LOCK_TASKS_WEBHOOK_URL or not settings.PADWORD_LOCK_TASKS_WEBHOOK_SECRET:
            raise CommandError('Configure PADWORD_LOCK_TASKS_WEBHOOK_URL and PADWORD_LOCK_TASKS_WEBHOOK_SECRET.')

        try:
            lock_file = open('/run/lock/padword-lock-tasks.lock', 'a')
        except OSError as exc:
            raise CommandError(f'Could not open the lock task worker lock: {exc}') from exc

        with lock_file:
            try:
                flock(lock_file, LOCK_EX | LOCK_NB)
            except BlockingIOError as exc:
                raise CommandError('The lock task worker is already running.') from exc

            stop = Event()

            def stop_worker(signum, frame):
                stop.set()

            handlers = {sig: signal.signal(sig, stop_worker) for sig in (signal.SIGINT, signal.SIGTERM)}
            try:
                with ThreadPoolExecutor(max_workers=1, thread_name_prefix='lock-tasks') as executor:
                    executor.submit(process_lock_tasks, stop).result()
            finally:
                for sig, handler in handlers.items():
                    signal.signal(sig, handler)
