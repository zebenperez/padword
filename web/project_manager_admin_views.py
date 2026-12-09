"""Cross-project workspace for the project-management supervisor.

This intentionally has its own URL set and templates.  It shares the project
configuration helpers with the administrators' workspace, while keeping the
supervisor UI independent from both ``project_manager`` and ``admins``.
"""
from django.core.paginator import Paginator
from django.contrib import messages
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils.translation import ugettext_lazy as _
import json
import logging
import secrets

from padword.commons import get_or_none, get_param, new_ui_slug, show_exc
from padword.decorators import group_required
from . import project_manager_views as manager_views
from . import views as project_views

logger = logging.getLogger(__name__)

PLATFORM_USER_MENUS = (
    ('guests', 'guests-by-project', 'fa-users', 'Huéspedes', 'Guests'),
    ('locks', 'locks-by-project2', 'fa-door-closed', 'Cerraduras', 'Locks'),
    ('gateways', 'gateways-by-project2', 'fa-signal', 'Gateways', 'Gateways'),
    ('keycard', 'keycard-number-by-project', 'fa-address-card', 'Consultar tarjeta', 'Look up card'),
)


_rooms_access = group_required('project_manager_admin')
rooms = _rooms_access(manager_views.rooms.__wrapped__)
rooms_search = _rooms_access(manager_views.rooms_search.__wrapped__)
rooms_form = _rooms_access(manager_views.rooms_form.__wrapped__)
rooms_update = _rooms_access(manager_views.rooms_update.__wrapped__)
rooms_remove = _rooms_access(manager_views.rooms_remove.__wrapped__)
rooms_multiple = _rooms_access(manager_views.rooms_multiple.__wrapped__)
rooms_multiple_save = _rooms_access(manager_views.rooms_multiple_save.__wrapped__)


def _workspace_route(request, suffix):
    route_name = getattr(getattr(request, 'resolver_match', None), 'url_name', '')
    prefix = 'projects-integrations' if route_name.startswith('projects-integrations') else 'projects-manager-admin'
    return '{}-{}'.format(prefix, suffix)


def _suggested_password():
    """Generate a copyable, validator-friendly password for a new account."""
    return secrets.token_urlsafe(18)


def _paginate(request, items):
    rows = request.session.get('projects_manager_admin_rows', 10)
    page = request.session.get('projects_manager_admin_page', 1)
    paginator = Paginator(items, rows)
    return paginator.get_page(page), paginator.count


def _project_context(project, current_tab=''):
    """Build the full project configuration context for the supervisor."""
    aux = project_views.get_or_create_projectaux(project)
    user_lock = project_views.get_or_create_user_lock(project.uuid)
    return {
        'obj': project,
        'project': project,
        'aux': aux,
        'companies': project_views.Company.objects.all(),
        'user_lock': user_lock,
        'user_sensibo': project_views.get_or_create_user_sensibo(project.uuid),
        'user_avantio': project_views.get_or_create_user_avantio(project.uuid),
        'user_avaibook': project_views.get_or_create_user_avaibook(project.uuid),
        'user_winhotel': project_views.get_or_create_user_winhotel(project.uuid),
        'user_stripe': project_views.get_or_create_user_stripe(project.uuid),
        'user_mews': project_views.get_or_create_user_mews(project.uuid),
        'user_cloudbeds': project_views.get_or_create_user_cloudbeds(project.uuid),
        'user_cars': project_views.get_or_create_user_cars(project.uuid),
        'user_paytef': project_views.get_or_create_user_paytef(project.uuid),
        'user_zkteco': project_views.get_or_create_user_zkteco(project.uuid),
        'user_roomraccoon': project_views.get_or_create_user_roomraccoon(project.uuid),
        'user_octorate': project_views.get_or_create_user_octorate(project.uuid),
        'user_caldea': project_views.get_or_create_user_caldea(project.uuid),
        'project_regime_list': [item.regime for item in project.regimes.all()],
        'regime_list': project_views.Regime.objects.filter(project_uuid=''),
        'point_of_sale_list': project_views.PointOfSale.objects.filter(project_uuid=project.uuid),
        'invitation_list': project_views.Invitation.objects.filter(project_uuid=project.uuid),
        'thirdpart_list': project_views.Thirdpart.objects.all(),
        'guest_type_list': project_views.GuestType.objects.filter(project_uuid=project.uuid),
        'access_zones': project_views.WristbandAccessZone.objects.filter(project_uuid=project.uuid),
        'memberships': project_views.ProjectUser.objects.filter(
            project_uuid=project.uuid,
        ).order_by('username'),
        'form': project_views.Form.objects.filter(
            form_type__code='tpv', form_type__project_uuid=project.uuid,
        ).first(),
        'current_tab': current_tab,
        'is_project_manager_admin_workspace': True,
        'suggested_password': _suggested_password(),
    }


@group_required('project_manager_admin')
def projects(request):
    items, total_items = _paginate(request, project_views.Project.objects.all())
    project_views._add_lock_token_validity(items)
    return render(request, 'web/projects-manager-admin/projects.html', {
        'items': items,
        'total_items': total_items,
        'page_url': 'projects-manager-admin-page-rows',
        'active': 'projects',
    })


@group_required('project_manager_admin')
def projects_search(request):
    search_term = get_param(request.GET, 's-name').strip()
    items = project_views.Project.objects.all()
    if search_term:
        # The UI advertises both fields.  A single Q query also avoids the
        # duplicate/empty result behaviour caused by combining querysets.
        items = items.filter(
            Q(name__icontains=search_term)
            | Q(company__name__icontains=search_term)
        ).distinct()
    items, total_items = _paginate(request, items)
    project_views._add_lock_token_validity(items)
    return render(request, 'web/projects-manager-admin/project-list.html', {
        'items': items,
        'total_items': total_items,
        'page_url': 'projects-manager-admin-page-rows',
    })


@group_required('project_manager_admin')
def projects_page_rows(request, page=1, rows=10):
    request.session['projects_manager_admin_page'] = page
    request.session['projects_manager_admin_rows'] = rows
    return redirect(request.META.get('HTTP_REFERER') or reverse('projects-manager-admin'))


@group_required('project_manager_admin')
def projects_details(request, obj_id, current_tab=''):
    try:
        project = get_or_none(project_views.Project, obj_id)
        if project is None:
            return render(request, 'error_exception.html', {'exc': 'Project not found!'})
        return render(
            request,
            'web/projects-manager-admin/project-details.html',
            _project_context(project, current_tab),
        )
    except Exception as exc:
        logger.exception('Could not render project-manager-admin project %s', obj_id)
        return render(request, 'error_exception.html', {'exc': show_exc(exc)})


@group_required('project_manager_admin')
def projects_form(request):
    """Create a project shell, then expose the supervisor-specific form."""
    project = project_views.Project.objects.create(
        company=project_views.Company.objects.filter(active=1).first(),
        uuid=new_ui_slug(project_views.Project),
    )
    context = _project_context(project)
    context['is_new'] = True
    return render(request, 'web/projects-manager-admin/project-form.html', context)


@group_required('project_manager_admin')
def project_user_token(request):
    lock_user = get_or_none(project_views.ProjectLockUser, request.GET.get('obj_id'))
    if lock_user is not None:
        lock_user.get_token()
    return render(request, 'web/projects-manager/project-token.html', {'user_lock': lock_user})


@group_required('project_manager_admin')
def project_user_refresh_token(request):
    project = get_or_none(project_views.Project, request.GET.get('obj_id'))
    lock_user = project.lock_user if project is not None else None
    if lock_user is not None:
        lock_user.get_new_token()
    return render(request, 'web/projects-manager/project-token.html', {'user_lock': lock_user})


def _supervisor_project(project_id):
    project = get_or_none(project_views.Project, project_id)
    if project is None:
        return None
    return project


@group_required('project_manager_admin')
def project_users(request, project_id):
    project = _supervisor_project(project_id)
    if project is None:
        return render(request, 'error_exception.html', {'exc': 'Project not found!'})
    memberships = project_views.ProjectUser.objects.filter(
        project_uuid=project.uuid,
    ).order_by('username')
    return render(request, 'web/projects-manager-admin/project-users.html', {
        'project': project,
        'memberships': memberships,
        'suggested_password': _suggested_password(),
    })


def _assign_platform_menus(membership):
    for order, (code, route, icon, name_es, name_en) in enumerate(PLATFORM_USER_MENUS, start=1):
        menu = project_views.Menu.objects.filter(code=code, promo=False).first()
        if menu is None:
            menu = project_views.Menu.objects.create(
                code=code, url=reverse(route), ico=icon,
                name=json.dumps({'ES': name_es, 'EN': name_en}),
            )
        membership.menus_mod.create(menu=menu, order=order)


@group_required('project_manager_admin')
def project_user_create(request, project_id):
    users_route = _workspace_route(request, 'project-users')
    if request.method != 'POST':
        return redirect(users_route, project_id=project_id)

    project = _supervisor_project(project_id)
    if project is None:
        return render(request, 'error_exception.html', {'exc': 'Project not found!'})

    username = request.POST.get('username', '').strip()
    email = request.POST.get('email', '').strip()
    password = request.POST.get('password', '')
    account_type = request.POST.get('account_type', 'platform')
    group_name = 'api' if account_type == 'api' else 'projects'
    if not username:
        messages.error(request, _('Username is required.'))
        return redirect(users_route, project_id=project.id)

    user = project_views.User.objects.filter(username=username).first()
    is_new_user = user is None
    if is_new_user:
        if not password:
            messages.error(request, _('A password is required for a new user.'))
            return redirect(users_route, project_id=project.id)
        candidate = project_views.User(username=username, email=email)
        try:
            validate_password(password, candidate)
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
            return redirect(users_route, project_id=project.id)

    try:
        with transaction.atomic():
            if is_new_user:
                user = project_views.User.objects.create_user(
                    username=username, email=email, password=password,
                )
            else:
                # Serialize updates to memberships, which have no uniqueness constraint.
                user = project_views.User.objects.select_for_update().get(pk=user.pk)

            # Serialize creation of shared menu entries when provisioning this group.
            group, _group_created = project_views.Group.objects.select_for_update().get_or_create(name=group_name)
            user.groups.add(group)
            memberships = project_views.ProjectUser.objects.filter(
                project_uuid=project.uuid, username=user.username,
            )
            if not memberships.exists():
                assign_platform_menus = group_name == 'projects' and users_route == 'projects-manager-admin-project-users'
                menu_defaults = {'menus': ''} if assign_platform_menus else {}
                membership = project_views.ProjectUser.objects.create(
                    project_uuid=project.uuid, username=user.username, **menu_defaults,
                )
                if assign_platform_menus:
                    _assign_platform_menus(membership)
    except Exception:
        logger.exception(
            'Could not save user %s for project %s', username, project.uuid,
        )
        if user is None:
            messages.error(request, _('The user could not be created.'))
        else:
            messages.error(request, _('The user could not be associated with the project.'))
    else:
        if is_new_user:
            messages.success(request, _('User created and associated with the project.'))
        else:
            messages.success(request, _('Existing user associated with the project.'))
    return redirect(users_route, project_id=project.id)
