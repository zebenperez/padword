import re

from django.core.exceptions import PermissionDenied
from django.db import router, transaction
from django.db.models.deletion import ProtectedError, RestrictedError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from bookings.models import Form, FormInstance
from guest.models import Notification
from padword.decorators import ajax_login_required
from user_remote.models import PWUser

from .models import Channel, Company, Device, Project, ProjectUser
from .models_lock import Lock, LockCron


DELETE_MODELS = {
    model._meta.label_lower: model for model in (
        Channel, Company, Device, Form, FormInstance, Lock, LockCron, Notification, Project, PWUser,
    )
}
PROJECT_MODELS = {Channel, Device, Form, LockCron, Notification}
ADMIN_ONLY_MODELS = {Company, FormInstance, Project, PWUser}


def _can_delete_globally(user, model, groups):
    supervisor = 'project_manager_admin' in groups
    if model is Company and groups & {'project_manager_admin', 'manager_admin'}:
        raise PermissionDenied
    if model in {Lock, Project} and supervisor and 'admins' not in groups:
        raise PermissionDenied
    return user.is_superuser or 'admins' in groups or (supervisor and model not in ADMIN_ONLY_MODELS)


def _project_uuid(obj):
    if isinstance(obj, Form):
        if obj.category:
            category = obj.get_category
            return category.project_uuid if category else None
        return obj.form_type.project_uuid if obj.form_type_id else None
    if isinstance(obj, Device):
        return obj.channel.project.uuid if obj.channel_id and obj.channel.project_id else None
    if isinstance(obj, Channel):
        return obj.project.uuid if obj.project_id else None
    return obj.project_uuid


def _check_project_access(user, obj, groups):
    project_uuid = _project_uuid(obj)
    if not project_uuid:
        raise Http404
    projects = Project.objects.filter(uuid=project_uuid)
    if isinstance(obj, Lock):
        if 'project_integrations' not in groups:
            projects = projects.filter(manager=user)
        if projects.exists():
            return
    elif projects.exists() and ProjectUser.objects.filter(
        project_uuid=project_uuid, username=user.username,
    ).exists():
        return
    raise Http404


@require_POST
@ajax_login_required
@csrf_protect
def autoremove_obj(request):
    if not request.user.is_active:
        raise PermissionDenied
    model = DELETE_MODELS.get(request.POST.get('model_name', '').lower())
    obj_id = request.POST.get('obj_id', '')
    if model is None or not re.fullmatch(r'[1-9][0-9]{0,18}', obj_id) or int(obj_id) > 2**63 - 1:
        return HttpResponse('Invalid deletion request.', status=400)

    groups = set(request.user.groups.values_list('name', flat=True))
    global_access = _can_delete_globally(request.user, model, groups)
    if not global_access:
        can_manage_project = model in PROJECT_MODELS and 'projects' in groups
        can_manage_locks = model is Lock and groups & {'project_manager', 'project_integrations'}
        if not (can_manage_project or can_manage_locks):
            raise PermissionDenied

    database = router.db_for_write(model)
    try:
        with transaction.atomic(using=database):
            obj = get_object_or_404(model.objects.using(database).select_for_update(), pk=obj_id)
            if not global_access:
                _check_project_access(request.user, obj, groups)
            obj.delete(using=database)
    except (ProtectedError, RestrictedError):
        return HttpResponse('Related records prevent deletion.', status=409)
    return HttpResponse(status=204)
