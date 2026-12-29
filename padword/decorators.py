from functools import wraps

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render, redirect
from django.urls import resolve
from web.models import ProjectUser, Project, Waiter
from contents.models import CategoryUser

import logging
logger = logging.getLogger(__name__)

PROJECT_MANAGER_ADMIN_GROUP = 'project_manager_admin'

# The supervisor uses a dedicated project workspace.  Some shared admin
# endpoints remain available for its configuration controls, but these views
# must not expose the legacy administrators' project UI.
PROJECT_MANAGER_ADMIN_BLOCKED_VIEWS = {
    ('web.views', 'projects'),
    ('web.views', 'projects_page_rows'),
    ('web.views', 'project_search'),
    ('web.views', 'project_form'),
    ('web.views', 'project_details'),
    ('web.views', 'project_remove'),
}


def is_project_manager_admin(user):
    """Whether ``user`` is the cross-project projects supervisor."""
    return (
        user.is_authenticated
        and user.groups.filter(name=PROJECT_MANAGER_ADMIN_GROUP).exists()
    )


def ajax_login_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return HttpResponse('Please sign in to save changes.', status=401)
        return view(request, *args, **kwargs)

    return wrapped


def require_cron_updates_enabled(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not getattr(settings, 'CRON_UPDATES_ENABLED', False):
            return HttpResponse('Schedule changes are temporarily unavailable.', status=503)
        return view(request, *args, **kwargs)

    return wrapped


def group_required(*group_names):
    def _method_wrapper(f):
        @wraps(f)
        def _arguments_wrapper(request, *args, **kwargs) :
            logger.info("[{}]: \"{}\"".format(request.user, request.path_info))
            if request.user.is_authenticated and request.user.is_active:
                groups = set(request.user.groups.values_list('name', flat=True))
                if 'guests' in groups and (groups != {'guests'} or request.user.is_staff or request.user.is_superuser):
                    return HttpResponseForbidden('Guest account unavailable.')
                # The project supervisor has the project-management capabilities
                # traditionally guarded by the ``admins`` portal group, but is
                # neither a Django staff user nor a superuser.  Individual
                # destructive project operations still apply their own, more
                # restrictive policy in their views.
                is_supervisor = (
                    'admins' in group_names
                    and PROJECT_MANAGER_ADMIN_GROUP in groups
                    and 'admins' not in groups
                )
                if is_supervisor and (f.__module__, f.__name__) in PROJECT_MANAGER_ADMIN_BLOCKED_VIEWS:
                    return redirect('projects-manager-admin')
                if (groups.intersection(group_names)
                        or is_supervisor or request.user.is_superuser):
                    cu = CategoryUser.objects.filter(username=request.user.username).first()
                    if cu != None:
                        request.category_user = cu
                        #request.category_id = cu.category.id

                    pu = None
                    if "project" in request.session and request.session["project"] != "":
                        pu = ProjectUser.objects.filter(project_uuid=request.session["project"], username=request.user.username).first()
                    if pu == None:
                        pu = ProjectUser.objects.filter(username=request.user.username).first()
                    if pu != None and pu.project != None:
                        request.project_id = pu.project.id
                        if "project" not in request.session or request.session["project"] == "":
                            request.session["project"] = pu.project.uuid

                    waiter = Waiter.objects.filter(username=request.user.username).first()
                    if waiter != None:
                        request.waiter = waiter
                    return f(request, *args, **kwargs)
                #else:
                #	return (render(request, "generic/error_exception.html", {'exc':"This user have not permission to access to this section"}))
            return redirect('auth_login')
        return _arguments_wrapper
    return _method_wrapper

