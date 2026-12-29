from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404

from web.models import Project, ProjectUser


GLOBAL_ADMIN_GROUPS = frozenset({'admins', 'project_manager_admin'})
LOCK_ADMIN_GROUPS = GLOBAL_ADMIN_GROUPS | {'project_integrations'}
LOCK_OPERATION_GROUPS = LOCK_ADMIN_GROUPS | {'project_subadmin', 'project_satadmin'}


def user_groups(user):
    return set(user.groups.values_list('name', flat=True))


def is_guest_only_account(user):
    return (
        user.is_active
        and not user.is_staff
        and not user.is_superuser
        and user_groups(user) == {'guests'}
        and not user.user_permissions.exists()
    )


def authorized_projects(user, *, global_groups=GLOBAL_ADMIN_GROUPS, managers=False):
    projects = Project.objects.all()
    if not user.is_authenticated or not user.is_active:
        return projects.none()
    groups = user_groups(user)
    if user.is_superuser or groups & global_groups:
        return projects

    scope = Q(pk__in=[])
    if 'projects' in groups:
        memberships = ProjectUser.objects.filter(username=user.username).values('project_uuid')
        scope |= Q(uuid__in=memberships)
    if managers and 'project_manager' in groups:
        scope |= Q(manager_id=user.pk)
    return projects.filter(scope)


def active_project(request):
    memberships = ProjectUser.objects.filter(username=request.user.username).values('project_uuid')
    return get_object_or_404(Project, pk=getattr(request, 'project_id', None), uuid__in=memberships)


def object_or_404(queryset, pk, **filters):
    try:
        return get_object_or_404(queryset, pk=pk, **filters)
    except (ValidationError, ValueError, OverflowError):
        raise Http404 from None


def project_object_or_404(model, pk, projects, project_field='project_uuid'):
    # Guest and project records can live on different database aliases.
    obj = object_or_404(model, pk)
    if not projects.filter(uuid=getattr(obj, project_field)).exists():
        raise Http404
    return obj
