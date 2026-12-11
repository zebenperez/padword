import logging
import re
from datetime import time
from subprocess import SubprocessError

from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, router, transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404

from padword.cron_jobs import cron_updates
from padword.decorators import is_project_manager_admin
from web.models import Project, ProjectUser


logger = logging.getLogger(__name__)


def edit_cron_schedule(request, model, schedule):
    obj_id = request.POST.get('obj_id', '')
    if not re.fullmatch(r'[1-9][0-9]{0,18}', obj_id) or int(obj_id) > 2**63 - 1:
        return HttpResponse('Invalid schedule object.', status=400)

    database = router.db_for_write(model)
    try:
        with cron_updates() as cron, transaction.atomic(using=database):
            obj = get_object_or_404(model.objects.using(database).select_for_update(), pk=obj_id)
            field, value, hour, minute, function, identifier = schedule(request, obj)
            setattr(obj, field, value)
            obj.save(using=database, update_fields=[field])
            cron.apply(hour, minute, function, identifier)
    except ValueError:
        return HttpResponse('Invalid schedule value.', status=400)
    except (OSError, DatabaseError, SubprocessError):
        logger.exception('Could not update the schedule for %s id=%s', model._meta.label, obj_id)
        return HttpResponse('Could not update the schedule.', status=503)
    return HttpResponse('Saved!')


def require_schedule_project(request, project_uuid):
    project = get_object_or_404(Project, uuid=project_uuid)
    user = request.user
    if (user.is_superuser or is_project_manager_admin(user) or user.groups.filter(
        name__in=('admins', 'project_admin', 'project_integrations'),
    ).exists()):
        return
    if project.manager_id == user.pk and user.groups.filter(name='project_manager').exists():
        return
    if user.groups.filter(name='projects').exists() and ProjectUser.objects.filter(
        username=user.username, project_uuid=project.uuid,
    ).exists():
        return
    raise PermissionDenied


def schedule_time(value):
    if not re.fullmatch(r'[0-9]{2}:[0-9]{2}', value):
        raise ValueError('Expected HH:MM.')
    hour, minute = map(int, value.split(':'))
    return time(hour, minute)
