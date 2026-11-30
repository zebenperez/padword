"""Project workspace for users in the ``project_integrations`` group.

The integration workspace deliberately exposes a different set of decorated
view callables from ``project_manager``.  The underlying behaviours are kept
in sync for now; permissions can be changed endpoint by endpoint here without
altering the project-manager workspace.
"""

from datetime import datetime

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from padword.decorators import group_required

from . import project_manager_views as manager_views
from . import project_manager_admin_views as manager_admin_views
from .models import Company, Project, ProjectAux, ProjectLockUser, Thirdpart


def _for_integrations(view):
    """Reuse a workspace implementation with this workspace's authorization."""
    return group_required('project_integrations')(view.__wrapped__)


projects_form = _for_integrations(manager_views.projects_form)
project_user_token = _for_integrations(manager_views.project_user_token)
project_user_refresh_token = _for_integrations(manager_views.project_user_refresh_token)
categories_by_project = _for_integrations(manager_views.categories_by_project)
companies = _for_integrations(manager_views.companies)
companies_search = _for_integrations(manager_views.companies_search)
companies_form = _for_integrations(manager_views.companies_form)
rooms = _for_integrations(manager_views.rooms)
rooms_search = _for_integrations(manager_views.rooms_search)
rooms_form = _for_integrations(manager_views.rooms_form)
rooms_update = _for_integrations(manager_views.rooms_update)
rooms_remove = _for_integrations(manager_views.rooms_remove)
rooms_multiple = _for_integrations(manager_views.rooms_multiple)
rooms_multiple_save = _for_integrations(manager_views.rooms_multiple_save)
project_users = _for_integrations(manager_admin_views.project_users)
project_user_create = _for_integrations(manager_admin_views.project_user_create)


@group_required('project_integrations')
def projects(request):
    """Project list rendered with the integrations-specific templates."""
    items = Project.objects.all()
    return render(request, 'web/projects-integrations/projects.html', {
        'items': items,
        'total_items': items.count(),
        'active': 'projects',
    })


@group_required('project_integrations')
def projects_search(request):
    name = request.GET.get('s-name', '')
    items = Project.objects.all()
    if name:
        items = items.filter(name__icontains=name)
    return render(request, 'web/projects-integrations/project-list.html', {
        'items': items,
    })


@group_required('project_integrations')
def projects_page_rows(request, page=1, rows=10):
    request.session['projects_integrations_page'] = page
    request.session['projects_integrations_rows'] = rows
    return redirect('projects-integrations')


@group_required('project_integrations')
def projects_details(request, obj_id, current_tab=''):
    """Dedicated editor for integration users, independent from manager HTML."""
    project = get_object_or_404(Project, id=obj_id)
    context = manager_admin_views._project_context(project, current_tab)
    context.update({
        'is_project_manager_admin_workspace': False,
        'is_integrations_workspace': True,
    })
    return render(request, 'web/projects-integrations/project-details.html', context)


@require_POST
@group_required('project_integrations')
def project_save(request, obj_id):
    """Save the integration editor's fields without using generic autosave."""
    project = get_object_or_404(Project, id=obj_id)
    aux, _ = ProjectAux.objects.get_or_create(project=project)

    for field in ('name', 'prefix', 'currency', 'time_zone', 'time_zone_name', 'used_languages'):
        setattr(project, field, request.POST.get(field, '').strip())
    project.active = 1 if request.POST.get('active') else 0

    try:
        project.guest_delete = int(request.POST.get('guest_delete', project.guest_delete))
    except (TypeError, ValueError):
        messages.error(request, 'El número de días debe ser un valor entero.')
        return redirect('projects-integrations-details', obj_id=project.id)

    company_id = request.POST.get('company')
    project.company = get_object_or_404(Company, id=company_id) if company_id else None
    expiration = parse_date(request.POST.get('expiration', ''))
    if expiration:
        project.expiration = datetime.combine(expiration, datetime.min.time())
    project.save()

    for field in ('contact_name', 'contact_email', 'contact_phone', 'user_web', 'user_api', 'fee', 'payment_method', 'paid'):
        setattr(aux, field, request.POST.get(field, '').strip())
    aux.save()

    messages.success(request, 'Proyecto actualizado.')
    return redirect('projects-integrations-details', obj_id=project.id)
