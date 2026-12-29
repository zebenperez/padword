from django.core.exceptions import PermissionDenied
from django.http import Http404

from connector.cloudbeds_auth import normalize_property_id
from padword.project_access import (
    GLOBAL_ADMIN_GROUPS, LOCK_OPERATION_GROUPS, authorized_projects, user_groups,
)
from web.models_lock import LockGroup


MEMBERSHIP_MODELS = {
    'web.projectuser', 'bookings.guestuser', 'contents.categoryuser',
    'guest.guestaccesslink', 'guest.keycard', 'guest.keycode', 'web.integrationprojectlink',
}
ADMIN_ONLY_MODELS = {'web.lockuser', 'web.lockekey', 'guest.guestcard'}
INTEGRATION_FIELDS = {
    'connector.projectwinhoteluser': {
        'days', 'end_time', 'ftp', 'ftp_filename', 'import_operator', 'ini_time',
        'source_code', 'target_code', 'update_all_prices', 'update_checkin',
    },
    'connector.projectzktecouser': {'dep', 'server', 'token'},
}
SALES_SCOPE_FIELDS = {
    'bookings.form': {'uuid', 'category', 'form_type', 'form_type_id'},
    'bookings.formtype': {'code', 'project_uuid'},
    'bookings.forminstance': {'form_uuid', 'guest_uuid'},
    'contents.category': {'uuid', 'project_uuid'},
}
PROJECT_EDIT_GROUPS = LOCK_OPERATION_GROUPS | {'project_admin'}
SCOPED_MODELS = {
    'connector.projectcloudbedsuser',
    'guest.guest', 'guest.guestcar', 'guest.gueststripe', 'guest.message',
    'web.lock', 'web.project', 'web.projectlockuser',
}


def authorize_project_autosave(request, app, model, obj, changes, *, creating=False):
    label = f'{app}.{model}'.lower()
    user = request.user
    fields = {name.lower() for name in changes}
    if not user.is_active or label in MEMBERSHIP_MODELS or fields & {'id', 'pk'}:
        raise PermissionDenied
    groups = user_groups(user)
    if user.username.casefold().startswith('guest_') or 'guests' in groups:
        raise PermissionDenied
    is_admin = user.is_superuser or bool(groups & GLOBAL_ADMIN_GROUPS)
    if not is_admin and fields & SALES_SCOPE_FIELDS.get(label, set()):
        raise PermissionDenied
    if not is_admin and (app.lower() in {'connector', 'sensibo'} or label in ADMIN_ONLY_MODELS):
        raise PermissionDenied
    if label == 'guest.guestcard':
        if request.method != 'POST' or creating or not fields <= {'number', 'date', 'code'}:
            raise PermissionDenied
        if obj is None:
            raise Http404
        if 'lang' in request.POST or any(
            not isinstance(value, str) or len(value) > obj._meta.get_field(field).max_length
            for field, value in changes.items()
        ):
            raise PermissionDenied
        return
    if label in INTEGRATION_FIELDS:
        if not is_admin or creating or not fields <= INTEGRATION_FIELDS[label]:
            raise PermissionDenied
        if obj is None:
            raise Http404
        for field in fields & {'ftp', 'token', 'server'}:
            value = changes.get(field)
            if (
                request.method != 'POST' or 'lang' in request.POST or not isinstance(value, str)
                or len(value) > obj._meta.get_field(field).max_length
            ):
                raise PermissionDenied
        return
    if label not in SCOPED_MODELS:
        return

    if label == 'connector.projectcloudbedsuser':
        if not is_admin or creating or 'project_uuid' in fields:
            raise PermissionDenied
        if obj is None:
            raise Http404
        if changes.get('property_id'):
            try:
                normalize_property_id(changes['property_id'])
            except ValueError:
                raise PermissionDenied from None
        return

    if label.startswith('guest.'):
        global_groups = GLOBAL_ADMIN_GROUPS
        managers = False
    else:
        global_groups = PROJECT_EDIT_GROUPS if label in {'web.project', 'web.projectlockuser'} else LOCK_OPERATION_GROUPS
        managers = True
    global_access = user.is_superuser or bool(groups & global_groups)
    projects = authorized_projects(user, global_groups=global_groups, managers=managers)

    if creating:
        if label == 'web.project' and (is_admin or (
            groups & {'project_manager', 'project_integrations'} and changes.get('manager') == str(user.pk)
        )):
            return
        raise PermissionDenied
    if obj is None:
        raise Http404

    if label == 'web.project':
        if not global_access and ('project_manager' not in groups or obj.manager_id != user.pk):
            raise Http404
        if not is_admin and fields & {'uuid', 'manager', 'manager_id'}:
            raise PermissionDenied
        return

    if label.startswith('guest.'):
        guest = obj if label == 'guest.guest' else obj.guest
        project_uuid = guest.project_id if guest else None
        if fields & {'guest', 'guest_id'} or (not global_access and fields & {'project_id', 'uuid'}):
            raise PermissionDenied
    else:
        project_uuid = obj.project_uuid
        if not global_access and 'project_manager' not in groups and label == 'web.projectlockuser':
            raise PermissionDenied
        if not global_access and fields & {'uuid', 'project_uuid'}:
            if label != 'web.lock' or 'uuid' in fields or 'project_manager' not in groups:
                raise PermissionDenied

    if not global_access and not projects.filter(uuid=project_uuid).exists():
        raise Http404
    if 'project_uuid' in changes and not projects.filter(uuid=changes['project_uuid']).exists():
        raise Http404
    if label == 'web.lock' and changes.get('group_uuid') and not LockGroup.objects.filter(
        uuid=changes['group_uuid'], project_uuid=changes.get('project_uuid', project_uuid),
    ).exists():
        raise Http404
