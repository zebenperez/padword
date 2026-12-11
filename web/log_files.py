import os
import re
import stat
from pathlib import Path

from django.conf import settings
from django.http import Http404


LOG_FILENAME_PATTERN = re.compile(
    r'(?:logs\.txt|(?:cron[0-9]*|avantio|avaibook|winhotel|mews|cloudbeds|octorate|roomraccoon)\.log)'
    r'(?:\.(?:[0-9]+|bak[0-9]*)|-[0-9]{8})?(?:\.gz)?'
)


def archived_log_names(prefix):
    directory = getattr(settings, 'LOGPATH', None) or settings.BASE_DIR
    try:
        with os.scandir(directory) as entries:
            return sorted(
                entry.name for entry in entries
                if entry.name.startswith(prefix)
                and entry.name != 'logs.txt'
                and LOG_FILENAME_PATTERN.fullmatch(entry.name)
                and entry.is_file(follow_symlinks=False)
            )
    except OSError:
        return []


def downloadable_log_path(name):
    if not LOG_FILENAME_PATTERN.fullmatch(name):
        raise Http404

    directory = settings.BASE_DIR
    if name != 'logs.txt':
        directory = getattr(settings, 'LOGPATH', None) or directory
    path = Path(directory) / name
    try:
        if stat.S_ISREG(path.lstat().st_mode):
            return path
    except OSError:
        pass
    raise Http404


def open_log(path):
    def open_regular_file(filename, flags):
        fd = os.open(filename, flags | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError('Expected a regular log file')
        except OSError:
            os.close(fd)
            raise
        return fd

    return open(path, 'rb', opener=open_regular_file)
