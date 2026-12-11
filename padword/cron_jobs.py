import ast
import fcntl
import hashlib
import json
import os
import re
import shlex
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.conf import settings
from django_crontab.crontab import Crontab


EDITABLE_JOBS = {
    'avantio_booking_schedule', 'avantio_notification_schedule',
    'avaibook_booking_schedule', 'winhotel_booking_schedule',
    'winhotel_check_schedule', 'winhotel_price_schedule', 'winhotel_cancel_schedule',
    'mews_booking_schedule', 'cloudbeds_booking_schedule', 'octorate_booking_schedule',
    'cars_import_schedule', 'locks_tasks_schedule', 'wristband_access_schedule',
}


def read_cron_jobs(source):
    """Read the legacy CRONJOBS assignment as data, without importing the file."""
    statements = ast.parse(source).body
    if len(statements) != 1 or not isinstance(statements[0], ast.Assign):
        raise ValueError('Expected a single CRONJOBS assignment.')
    assignment = statements[0]
    if len(assignment.targets) != 1 or not isinstance(assignment.targets[0], ast.Name):
        raise ValueError('Expected a single CRONJOBS assignment.')
    if assignment.targets[0].id != 'CRONJOBS':
        raise ValueError('Expected a CRONJOBS assignment.')
    jobs = ast.literal_eval(assignment.value)
    if not isinstance(jobs, (list, tuple)) or any(
        not isinstance(job, (list, tuple)) or len(job) < 2 for job in jobs
    ):
        raise ValueError('Invalid CRONJOBS configuration.')
    return jobs


def cron_number(value, maximum, minimum=0):
    if not re.fullmatch(r'-1|[0-9]{1,2}', str(value)):
        raise ValueError('Invalid schedule value.')
    number = int(value)
    if number != -1 and not minimum <= number <= maximum:
        raise ValueError('Schedule value out of range.')
    return number


def _cron_field(value, maximum):
    value = str(value)
    if value == '*':
        return value
    if value.startswith('*/'):
        step = cron_number(value[2:], maximum + 1, minimum=1)
        return '0' if step == maximum + 1 else f'*/{step}'
    return str(cron_number(value, maximum))


def _replace_config(path, source):
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            if path.exists():
                temporary_path.chmod(path.stat().st_mode & 0o777)
            temporary.write(source)
            temporary.flush()
            os.fsync(temporary.fileno())
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def _run_crontab(executable, argument, **kwargs):
    return subprocess.run(
        [executable, argument], shell=False, capture_output=True, timeout=15,
        env=dict(os.environ, LC_ALL='C'), **kwargs,
    )


def _read_crontab(executable):
    result = _run_crontab(executable, '-l')
    if result.returncode == 1 and result.stderr.strip().startswith(b'no crontab for '):
        return b''
    result.check_returncode()
    return result.stdout


def _cron_path(path):
    return shlex.quote(os.fspath(path)).replace('%', r'\%')


def _changed_crontab(crontab, original, removed, added):
    hashes = [hashlib.md5(json.dumps(job, sort_keys=True).encode()).hexdigest() for job in removed]
    previous_jobs = {b'crontab run ' + job_hash.encode() for job_hash in hashes}
    comment = f'# {crontab.settings.CRONTAB_COMMENT}'.encode()
    lines = [
        line for line in original.splitlines(keepends=True)
        if not (line.rstrip().endswith(comment) and any(job in line for job in previous_jobs))
    ]
    crontab.settings.CRONJOBS = added
    crontab.add_jobs()
    if lines and not lines[-1].endswith(b'\n'):
        lines[-1] += b'\n'
    return b''.join(lines) + ''.join(crontab.crontab_lines).encode()


class CronUpdate:
    def __init__(self, path):
        self.path = path
        self.changed_config = False
        self.changed_crontab = False

    def apply(self, hour, minute, function, project_uuid):
        if function not in EDITABLE_JOBS:
            raise ValueError('Invalid scheduled task.')
        project_uuid = str(project_uuid)
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,255}', project_uuid):
            raise ValueError('Invalid schedule identifier.')
        disabled = any(str(value) in ('-1', '*/-1') for value in (hour, minute))
        if not disabled:
            hour, minute = _cron_field(hour, 23), _cron_field(minute, 59)

        try:
            self.old_source = self.path.read_bytes()
        except FileNotFoundError:
            self.old_source = None
        old_jobs = (read_cron_jobs(self.old_source) if self.old_source is not None
                    else getattr(settings, 'CRONJOBS', []))
        task = f'connector.cron.{function}'
        removed = [job for job in old_jobs if (
            job[1] == task and len(job) > 3 and isinstance(job[3], dict)
            and str(job[3].get('project_uuid')) == project_uuid
        )]
        added = []
        if not disabled:
            log_path = _cron_path(Path(settings.BASE_DIR, 'cron.log'))
            added.append((f'{minute} {hour} * * *', task, [], {'project_uuid': project_uuid}, f'>> {log_path}'))
        jobs = [job for job in old_jobs if job not in removed] + added

        crontab = Crontab(verbosity=0)
        crontab.settings.PYTHON_EXECUTABLE = _cron_path(crontab.settings.PYTHON_EXECUTABLE)
        crontab.settings.DJANGO_MANAGE_PATH = _cron_path(crontab.settings.DJANGO_MANAGE_PATH)
        self.executable = crontab.settings.CRONTAB_EXECUTABLE
        self.old_crontab = _read_crontab(self.executable)
        new_crontab = _changed_crontab(crontab, self.old_crontab, removed, added)
        if jobs != old_jobs:
            source = 'CRONJOBS = [\n' + ''.join(f'    {job!r},\n' for job in jobs) + ']\n'
            _replace_config(self.path, source.encode())
            self.changed_config = True
        if self.old_crontab != new_crontab:
            self.changed_crontab = True
            _run_crontab(self.executable, '-', input=new_crontab, check=True)

    def rollback(self):
        if self.changed_config:
            if self.old_source is None:
                self.path.unlink(missing_ok=True)
            else:
                _replace_config(self.path, self.old_source)
        if self.changed_crontab:
            _run_crontab(self.executable, '-', input=self.old_crontab, check=True)


@contextmanager
def cron_updates():
    if not getattr(settings, 'CRON_UPDATES_ENABLED', False):
        raise RuntimeError('Cron updates are temporarily disabled.')

    path = Path(settings.BASE_DIR, 'padword', 'cron_settings.py')
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        update = CronUpdate(path)
        try:
            yield update
        except Exception:
            update.rollback()
            raise


def update_cron(hour, minute, function, project_uuid):
    with cron_updates() as update:
        update.apply(hour, minute, function, project_uuid)
