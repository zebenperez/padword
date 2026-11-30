from django.shortcuts import render, redirect
from django.core.paginator import Paginator
from django.urls import reverse
from django.utils.translation import ugettext_lazy as _ 

from padword.commons import show_exc, get_or_none, get_param, new_ui_slug, get_session, get_int
from padword.decorators import group_required
from padword.email_lib import send_email
from .models import *
from .models_lock import *
from contents.models import Category
from bookings.models import Form, FormType

from django.conf import settings
import os, re, requests, time, datetime, csv


def _workspace_prefix(request):
    """Keep route names and session state within the current workspace."""
    route_name = getattr(getattr(request, 'resolver_match', None), 'url_name', '')
    if route_name.startswith('projects-manager-admin'):
        return 'projects-manager-admin'
    if route_name.startswith('projects-integrations'):
        return 'projects-integrations'
    return 'projects-manager'


def _workspace_session_key(request, name):
    return '{}_{}'.format(_workspace_prefix(request).replace('-', '_'), name)


def workspace_route_name(request, route):
    return '{}-{}'.format(_workspace_prefix(request), route)


def _can_access_project(request, project):
    """Integrations operates across all projects; managers keep ownership scope."""
    return (
        _workspace_prefix(request) == 'projects-integrations'
        or project.manager == request.user
    )


def _workspace_projects(request):
    if _workspace_prefix(request) == 'projects-integrations':
        return Project.objects.all()
    return Project.objects.filter(manager=request.user)


def get_or_create_projectaux(project):
    obj, created = ProjectAux.objects.get_or_create(project = project)
    return obj 


def paginate_projects(request, items):
    rows = request.session.get(_workspace_session_key(request, "rows"), 10)
    page = request.session.get(_workspace_session_key(request, "page"), 1)
    paginator = Paginator(items, rows)
    return paginator.get_page(page), paginator.count

'''
    Projects
'''
@group_required("project_manager")
def projects(request):
    try:
        if _workspace_session_key(request, "page") not in request.session:
            request.session[_workspace_session_key(request, "page")] = 1
        if _workspace_session_key(request, "rows") not in request.session:
            request.session[_workspace_session_key(request, "rows")] = 10

        items = _workspace_projects(request)
        items, total_items = paginate_projects(request, items)
        return render(request, "web/projects-manager/projects.html", {
            'items': items,
            'total_items': total_items,
            'page_url': 'projects-manager-page-rows',
            'active': 'projects',
        })
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("project_manager")
def projects_search(request):
    try:
        name = get_param(request.GET, "s-name")
        kwargs = {}
        if _workspace_prefix(request) != 'projects-integrations':
            kwargs['manager'] = request.user
        if name != "":
            kwargs["name__icontains"] = name
        items = Project.objects.filter(**kwargs)
        items, total_items = paginate_projects(request, items)
        return render(request, "web/projects-manager/project-list.html", {
            'items': items,
            'total_items': total_items,
            'page_url': 'projects-manager-page-rows',
        })
    except Exception as e:
        print (show_exc(e))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


@group_required("project_manager")
def projects_page_rows(request, page=1, rows=10):
    request.session[_workspace_session_key(request, "page")] = page
    request.session[_workspace_session_key(request, "rows")] = rows
    return redirect(request.META.get('HTTP_REFERER') or reverse(workspace_route_name(request, 'projects')))

@group_required("project_manager")
def projects_details(request, obj_id, current_tab=""):
    try:
        obj = get_or_none(Project, obj_id) 
        if obj is None or not _can_access_project(request, obj):
            return render(request, 'error_exception.html', {'exc': 'Permission denied!'})

        aux = get_or_create_projectaux(obj)
        # Projects managed outside the admin form may not yet have TTLock
        # credentials.  The autosave inputs require a persisted object ID.
        user_lock, _ = ProjectLockUser.objects.get_or_create(project_uuid=obj.uuid)
        context = {
            'obj': obj, 
            'aux': aux, 
            'companies': Company.objects.all(), 
            'thirdpart_list': Thirdpart.objects.all(), 
            'user_lock': user_lock,
        }
        return render(request, "web/projects-manager/project-details.html", context)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("project_manager")
def projects_form(request):
    try:
        #obj = get_or_none(Project, get_param(request.GET, "obj_id"))  
        #context = { 'obj': obj, 'companies': Company.objects.all(), 'uuid': new_ui_slug(Project) }
        context = { 'obj': None, 'companies': Company.objects.filter(manager=request.user), 'uuid': new_ui_slug(Project) }
        return render(request, "web/projects-manager/project-form.html", context)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("project_manager")
def project_user_token(request):
    obj = get_or_none(ProjectLockUser, request.GET["obj_id"]) if "obj_id" in request.GET else None
    if obj is None or not _can_access_project(request, obj.project):
        return render(request, 'error_exception.html', {'exc': 'Permission denied!'})
    if obj != None:
        obj.get_token()
    return render(request, "web/projects-manager/project-token.html", {'user_lock':obj,})

@group_required("project_manager")
def project_user_refresh_token(request):
    project = get_or_none(Project, get_param(request.GET, "obj_id"))
    if project is None or not _can_access_project(request, project):
        return render(request, 'error_exception.html', {'exc': 'Permission denied!'})
    user_lock = project.lock_user
    if user_lock != None:
        user_lock.get_new_token()
    return render(request, "web/projects-manager/project-token.html", {'user_lock':user_lock,})
    #return render(request, "web/projects-manager/project-form-token.html", {'obj': project, 'user_lock': user_lock,})

@group_required("project_manager")
def categories_by_project(request, project_id):
    project = Project.objects.get(uuid=project_id)
    cat = Category.objects.filter(project_uuid=project_id, parent__isnull=True).first()
    if cat == None:
        cat = Category.objects.create(
                project_uuid=project_id, 
                name=project.name, 
                uuid=new_ui_slug(Category),
                created_at=datetime.datetime.now(),
                is_active=1,
                updated_at=datetime.datetime.now()
        )
        emails = ["davidhdez@shidix.com", "zebenperez@shidix.com", "zebenperez@gmail.com", "a.serrano@padword.es"]
        send_email("Nueva PWA", f'Se ha creado una nueva PWA en el proyecto {project.name}', "no-reply@padword.com", emails)
    ft = FormType.objects.filter(name=cat.name, project_uuid=project.uuid).first()
    if ft == None:
        ft = FormType.objects.create(
                code = f'menu_{project.name[:5].lower()}', 
                name = cat.name, 
                template = "bookings/menus/menu_keys.html",
                template_base = "bookings/menus/menu_keys_base.html",
                template_login = "bookings/login/login_languages.html",
                project_uuid = project.uuid, 
                main = True)
    f = Form.objects.filter(category=cat.uuid).first()
    if f == None:
        f = Form.objects.create(category=cat.uuid, form_type=ft, uuid=new_ui_slug(Form))
    return render(request, "web/projects-manager/categories.html", {'project':project, 'item':cat, 'obj': f})

'''
    Companies
'''
@group_required("project_manager")
def companies(request):
    try:
        items = Company.objects.filter(manager=request.user)
        return render (request, "web/projects-manager/companies.html",{'items':items, 'active': 'companies'} )
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("project_manager")
def companies_search(request):
    try:
        name = get_param(request.GET, "s-name")
        kwargs = {'manager': request.user}
        if name != "":
            kwargs["name__icontains"] = name
        items = Company.objects.filter(**kwargs)
        return render(request, "web/projects-manager/companies-list.html", {'items': items,})
    except Exception as e:
        print (show_exc(e))
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("project_manager")
def companies_form(request):
    obj = get_or_none(Company, get_param(request.GET, "obj_id")) 
    uuid = obj.uuid if obj != None else new_ui_slug(Company)
    return render(request, "web/projects-manager/companies-form.html", {'obj': obj, 'uuid': uuid})

'''
    Rooms
'''
def get_rooms(request):
    name = get_session(request, _workspace_session_key(request, "room_search_name"))
    project_uuid = get_session(request, _workspace_session_key(request, "project"))

    item_list = {}
    group_list = LockGroup.objects.filter(project_uuid=project_uuid)
    for group in group_list:
        i_list = []
        kwargs = {'project_uuid': project_uuid}
        kwargs['lock_group_uuid'] = group.uuid if group != None else ""
        if name != "":
            kwargs['alias__icontains'] = name
        item_list[group.name] = Room.objects.filter(**kwargs)

    kwargs = {'project_uuid': project_uuid}
    # A room already assigned to a lock group must not also be shown as ungrouped.
    kwargs['lock_group_uuid'] = ""
    if name != "":
        kwargs['alias__icontains'] = name
    item_list["Sin grupo"] = Room.objects.filter(**kwargs)

    return item_list

@group_required("project_manager")
def rooms(request, project_uuid):
    try:
        request.session[_workspace_session_key(request, "project")] = project_uuid
        return render(request, "web/projects-manager/rooms.html", {
            'project': get_or_none(Project, project_uuid, 'uuid'),
            'item_list': get_rooms(request),
            'room_search_name': get_session(request, _workspace_session_key(request, "room_search_name")),
            'active': 'projects',
        })
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("project_manager")
def rooms_search (request):
    if "room_search_name" in request.GET:
        request.session[_workspace_session_key(request, "room_search_name")] = request.GET["room_search_name"]
    item_list = get_rooms(request)
    return render (request, "web/projects-manager/rooms-list.html", {"item_list": item_list})

@group_required("project_manager")
def rooms_form(request):
    try:
        project = get_or_none(Project, get_session(request, _workspace_session_key(request, "project")), "uuid")

        obj = get_or_none(Room, get_param(request.GET, "obj_id")) 
        uuid = obj.uuid if obj != None else new_ui_slug(Room)
        group_list = LockGroup.objects.filter(project_uuid = project.uuid)
        context = {'project': project, 'obj':obj, 'uuid':uuid, 'group_list':group_list}
        return render(request, "web/projects-manager/rooms-form.html", context)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("project_manager")
def rooms_update(request):
    try:
        # A room may have moved to another group, so its original card container
        # is no longer necessarily the right place to render the response.
        return render(request, "web/projects-manager/rooms-list.html", {"item_list": get_rooms(request)})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("project_manager")
def rooms_remove(request):
    obj = get_or_none(Room, request.GET["obj_id"]) if "obj_id" in request.GET else None
    if obj != None:
        lock_list = Lock.get_locks_by_room(obj)
        obj.unassign_locks(lock_list)
        obj.delete()

    item_list = get_rooms(request)
    return render (request, "web/projects-manager/rooms-list.html", {"item_list": item_list})

@group_required("project_manager")
def rooms_multiple(request):
    try:
        return render(request, "web/projects-manager/room-multiple.html", {})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("project_manager")
def rooms_multiple_save(request):
    try:
        project = get_or_none(Project, get_session(request, _workspace_session_key(request, "project")), "uuid")
        order = get_int(request.POST["order"])
        alias = request.POST["alias"]
        number = get_int(request.POST["number"])
        end_number = get_int(request.POST["end_number"]) + 1
        
        j = 0
        for i in range(number, end_number):
            obj = Room.objects.create(uuid = new_ui_slug(Room), project_uuid=project.uuid)
            obj.order = order + j
            obj.alias = "{} {}".format(alias, i)
            obj.number = i
            #obj.group = 
            obj.save()
            j += 1
        return redirect(workspace_route_name(request, 'rooms'), project_uuid=project.uuid)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})
