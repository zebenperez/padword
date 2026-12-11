from django.contrib.auth.decorators import login_required
from django.core import serializers
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render, redirect
from django.utils.translation import ugettext_lazy as _ 
from django.views.decorators.csrf import csrf_exempt
from django.conf import settings

from padword.commons import show_exc, get_or_none, get_param, get_random_str, new_ui_slug, translate, reverse_cardkey
from padword.commons import get_session, set_session
from padword.decorators import group_required
from padword.project_access import authorized_projects, object_or_404, project_object_or_404
from .models import *
from .models_lock import *

from datetime import datetime, timedelta
import os
import requests


def get_projects(request):
    search_value = request.session["project_search_name"] if "project_search_name" in request.session else ""
    list_rooms = []
    projects = Project.objects.filter(name__icontains=search_value) if search_value != "" else Project.objects.all()
    return projects

def search_rooms(request):
    search_value = request.session["room_search_name"] if "room_search_name" in request.session else ""
    kwargs = {}
    if search_value != "":
        kwargs["name__icontains"] = search_value
    return Room.objects.filter(**kwargs)

@group_required("admins")
def rooms (request):
    return render (request, "web/rooms/rooms.html", {'list_projects': [], 'active': 'rooms'})

@group_required("admins")
def room_list (request):
    return render (request, "web/rooms/rooms-list.html", {'list_projects': get_projects(request)})

@group_required("admins")
def rooms_search (request):
    set_session(request, "project_search_name")
    set_session(request, "room_search_name")
    return render (request, "web/rooms/rooms-list.html", {'list_projects': get_projects(request)})

@group_required("admins")
def room_form(request):
    try:
        #project = get_or_none(Project, request.GET["project"], field='uuid') if "project" in request.GET else None
        project_uuid = get_param(request.GET, "project")
        if "obj_id" in request.GET:
            obj = get_or_none(Room, request.GET["obj_id"])  
        else:
            obj = Room.objects.create(uuid = new_ui_slug(Room), project_uuid=project_uuid)
        group_list = LockGroup.objects.filter(project_uuid = project_uuid)

        return render(request, "web/rooms/room-form.html", {'obj': obj, 'group_list': group_list})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def room_save(request):
    try:
        obj = get_or_none(Room, request.GET["obj_id"])  
        return render(request, "web/rooms/room-card.html", {'item': obj,})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def room_remove(request):
    obj = get_or_none(Room, request.GET["obj_id"]) if "obj_id" in request.GET else None
    if obj != None:
        lock_list = Lock.get_locks_by_room(obj)
        obj.unassign_locks(lock_list)
        obj.delete()
    return render (request, "web/rooms/rooms-list.html", {'list_projects': get_projects(request)})

@group_required("admins", "project_manager", "project_integrations")
def room_set_group(request):
    try:
        obj = get_or_none(Room, request.GET["obj_id"])
        val = get_param(request.GET, "value")
        if obj != None:
            obj.lock_group_uuid = val
            obj.save()
            lock_list = Lock.get_locks_by_room(obj)
            value = val if val != "" else "0" #'0' es sin grupo para TTLOCK
            obj.set_locks_group(value, lock_list)
            return HttpResponse("")
        return HttpResponse(_("Error, room not found!"))
    except Exception as e:
        print(e)
        return HttpResponse("Error, {}".format(str(e)))

@group_required("admins")
def room_multiple(request):
    try:
        project = get_or_none(Project, get_param(request.GET, "project"), "uuid")
        group_list = LockGroup.objects.filter(project_uuid = project.uuid)
        return render(request, "web/rooms/room-multiple.html", {'project': project, 'group_list': group_list})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def room_multiple_save(request):
    try:
        project = get_or_none(Project, get_param(request.POST, "project_uuid"), "uuid")
        order = get_int(request.POST["order"])
        alias = request.POST["alias"]
        number = get_int(request.POST["number"])
        end_number = get_int(request.POST["end_number"]) + 1
        #group = request.POST["lock_group_uuid"]
        
        j = 0
        for i in range(number, end_number):
            obj = Room.objects.create(uuid = new_ui_slug(Room), project_uuid=project.uuid)
            obj.order = order + j
            obj.alias = "{} {}".format(alias, i)
            obj.number = i
            #obj.group = 
            obj.save()
            j += 1
        return redirect("rooms")
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def room_import_csv(request):
    try:
        project = get_or_none(Project, get_param(request.GET, "obj_id"), "uuid")
        return render(request, "web/rooms/room-import-csv.html", {'project': project})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def room_import(request):
    try:
        project = get_or_none(Project, get_param(request.POST, "project_uuid"), "uuid")
        f = request.FILES["file"]
        
        lines = f.read().decode('latin-1').splitlines()
        for line in lines:
            l = line.split(";")
            obj = Room.objects.create(uuid = new_ui_slug(Room), project_uuid=project.uuid)
            obj.order = get_int(l[0])
            obj.alias = l[1]
            #obj.number = get_int(l[2])
            obj.number = l[2]
            obj.save()
        return redirect("rooms")
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


'''
    Locks
'''
def get_date(dic, key_date, key_time, offset=""):
    date = get_param(dic, key_date)
    time = get_param(dic, key_time)
    default = datetime.now() + offset if offset != "" else datetime.now()
    return datetime.strptime("{} {}".format(date, time), "%Y-%m-%d %H:%M") if date != "" and time != "" else default

@group_required("admins", "projects")
def room_lock_details(request):
    lock = project_object_or_404(Lock, request.GET.get('obj_id'), authorized_projects(request.user))
    try:
        now = datetime.now()
        return render(request, "web/rooms/lock-details.html", {'obj': lock, 'ini_date': now, 'end_date': now+timedelta(days=7)})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def room_lock_list(request):
    items = Lock.objects.filter(project_uuid="", room="")
    return render(request, "web/rooms/lock-list.html", {'items': items, 'obj_id': request.GET["obj_id"]})

@group_required("admins", "projects")
def room_lock_add_card(request):
    lock = project_object_or_404(Lock, request.POST.get('lock_id'), authorized_projects(request.user))
    try:
        code = reverse_cardkey(get_param(request.POST, "code"))
        name = get_param(request.POST, "name")
        ini_date = get_date(request.POST, "ini_date", "ini_time")
        end_date = get_date(request.POST, "end_date", "end_time", timedelta(days=7))
        ini_date_gmt = lock.project.gmt_date(ini_date)
        end_date_gmt = lock.project.gmt_date(end_date)
        permanent = get_param(request.POST, "permanent")

        msg = ""
        if code != "":
            if permanent == "":
                errcode = lock.add_card(code, ini_date_gmt, end_date_gmt, name)
                #errcode = lock.add_card(code, ini_date, end_date, name)
            elif permanent != "":
                errcode = lock.add_card(code, ini_date_gmt, datetime(2099, 12, 31), name)
                #errcode = lock.add_card(code, ini_date, datetime(2099, 12, 31), name)
            msg = errcode if "Error" in str(errcode) else ""
        else:
            msg = _("ERROR: Code must not to be empty!")
        return render(request, "web/rooms/lock-details-cards.html", {"obj": lock, "msg": msg})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def room_lock_remove_card(request):
    lock = project_object_or_404(Lock, request.GET.get('obj_id'), authorized_projects(request.user))
    try:
        card_id = request.GET["card_id"]
        card = get_param(request.GET, "card")

        errcode = lock.remove_card(card_id, card)
        return render(request, "web/rooms/lock-details-cards.html", {"obj": lock})
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def room_lock_add_code(request):
    lock = project_object_or_404(Lock, request.POST.get('lock_id'), authorized_projects(request.user))
    try:
        code = get_param(request.POST, "code")
        name = get_param(request.POST, "name")
        ini_date = get_date(request.POST, "ini_date", "ini_time")
        end_date = get_date(request.POST, "end_date", "end_time", timedelta(days=7))
        ini_date_gmt = lock.project.gmt_date(ini_date)
        end_date_gmt = lock.project.gmt_date(end_date)
        permanent = get_param(request.POST, "permanent")
        one = get_param(request.POST, "one")

        msg = ""
        errcode = ""
        if permanent == "" and one == "" and code != "":
            errcode = lock.set_code(code, ini_date_gmt, end_date_gmt, name)
            #errcode = lock.set_code(code, ini_date, end_date, name)
        elif permanent != "" and code != "":
            errcode = lock.set_code(code, ini_date_gmt, datetime(2099, 12, 31), name)
            #errcode = lock.set_code(code, ini_date, datetime(2099, 12, 31), name)
        elif permanent != "" and code == "":
            errcode = lock.get_code(2, ini_date_gmt, datetime(2099, 12, 31))
            #errcode = lock.get_code(2, ini_date, datetime(2099, 12, 31))
        elif one != "":
            errcode = lock.get_code(1, ini_date_gmt, end_date_gmt)
            #errcode = lock.get_code(1, ini_date, end_date)
        msg = errcode if "Error" in str(errcode) else ""
        return render(request, "web/rooms/lock-details-codes.html", {"obj": lock, "msg": msg})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def room_lock_remove_code(request):
    lock = project_object_or_404(Lock, request.GET.get('obj_id'), authorized_projects(request.user))
    try:
        code_id = request.GET["code_id"]
        code = get_param(request.GET, "code")

        errcode = lock.remove_code(code_id, code)
        msg = errcode if "Error" in str(errcode) else ""
        return render(request, "web/rooms/lock-details-codes.html", {"obj": lock, "msg": msg})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def room_lock_add_ekey(request):
    lock = project_object_or_404(Lock, request.POST.get('lock_id'), authorized_projects(request.user))
    try:
        prefix = get_param(request.POST, "prefix")
        username = get_param(request.POST, "username")
        key_name = get_param(request.POST, "key_name")
        ini_date = get_date(request.POST, "ini_date", "ini_time")
        end_date = get_date(request.POST, "end_date", "end_time", timedelta(days=7))
        ini_date_gmt = lock.project.gmt_date(ini_date)
        end_date_gmt = lock.project.gmt_date(end_date)
        permanent = get_param(request.POST, "permanent")

        msg = ""
        if username != "" and key_name != "":
            if permanent == "":
                errcode = lock.add_ekey(username, key_name, ini_date_gmt, end_date_gmt)
                #errcode = lock.add_ekey(username, key_name, ini_date, end_date)
            elif permanent != "":
                errcode = lock.add_ekey(username, key_name, ini_date_gmt, datetime(2099, 12, 31))
                #errcode = lock.add_ekey(username, key_name, ini_date, datetime(2099, 12, 31))
            if "Error" in str(errcode):
                msg = errcode  
            else:
                lockEkey = LockEkey.objects.create(token=get_random_str(8), username=username, key_name=key_name, ini_date=ini_date_gmt, end_date=end_date_gmt, lock_uuid=lock.uuid, ekey_id = str(errcode))
                #lockEkey = LockEkey.objects.create(token=get_random_str(8), username=username, key_name=key_name, ini_date=ini_date, end_date=end_date, lock_uuid=lock.uuid, ekey_id = str(errcode))
        else:
            msg = _("ERROR: Code must not to be empty!")
        return render(request, "web/rooms/lock-details-ekeys.html", {"obj": lock, "msg": msg})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})


@group_required("admins", "projects")
def room_lock_remove_ekey(request):
    lockEkey = object_or_404(LockEkey, request.GET.get('obj_id'))
    lock = lockEkey.lock
    if lock is None or not authorized_projects(request.user).filter(uuid=lock.project_uuid).exists():
        raise Http404
    try:
        errcode = lock.remove_ekey(lockEkey.ekey_id)
        msg = errcode if "Error" in str(errcode) else ""
        lockEkey.delete()

        return render(request, "web/rooms/lock-details-ekeys.html", {"obj": lock, "msg": msg})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

def ekey_url(request, token):
    try:
        lockEkey = get_or_none(LockEkey, token, "token")
        return render(request, "web/rooms/ekey_links/{}_ekey.html".format(lockEkey.lock.project.name[:4].lower()), {"obj": lockEkey.lock,})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})


'''
    Rooms by project
'''
@group_required("admins", "projects")
def rooms_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        return render(request, "web/rooms-by-project/rooms.html", {'project': project, 'active': 'rooms'})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def room_list_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        return render(request, "web/rooms-by-project/rooms-list.html", {'project': project})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def rooms_search_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        set_session(request, "room_search_name")
        return render (request, "web/rooms-by-project/rooms-list.html", {'project': project})
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def room_form_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        obj = get_or_none(Room, request.GET["obj_id"])  
        group_list = LockGroup.objects.filter(project_uuid = project.uuid)
        return render(request, "web/rooms-by-project/room-form.html", {'obj': obj, 'group_list': group_list})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

'''
    Rooms by project2
'''
def get_rooms(request):
    project = get_or_none(Project, request.project_id)
    name = get_session(request, "room_search_name")

    item_list = {}
    count_list = {}
    group_list = LockGroup.objects.filter(project_uuid=project.uuid)
    for group in group_list:
        i_list = []
        kwargs = {'project_uuid': project.uuid}
        kwargs['lock_group_uuid'] = group.uuid if group != None else ""
        if name != "":
            kwargs['alias__icontains'] = name
        r_list = Room.objects.filter(**kwargs)
        item_list[group.name] = [r_list[:6], len(r_list)]

    kwargs = {'project_uuid': project.uuid, 'lock_group_uuid': ""}
    if name != "":
        kwargs['alias__icontains'] = name
    r_list = Room.objects.filter(**kwargs).order_by("order")
    item_list["-"] = [r_list[:6], len(r_list)]

    return item_list

@group_required("admins", "projects")
def rooms2_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        item_list = get_rooms(request)
        context = {'item_list': item_list, 'project': project}
        return render(request, "web/rooms-by-project/rooms2.html", context)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def rooms2_search_by_project(request):
    # Store the search under the same session key consumed by get_rooms().
    # Passing the search value as the key created a different session entry,
    # leaving room_search_name unchanged and therefore never filtering.
    set_session(request, "room_search_name")
    item_list = get_rooms(request)
    return render (request, "web/rooms-by-project/rooms-list2.html", {"item_list": item_list})

@group_required("admins", "projects")
def rooms2_get_all_cards(request):
    project_uuid = get_param(request.GET, "project_uuid")
    group_name = get_param(request.GET, "group")

    if group_name != "-":
        group = LockGroup.objects.filter(project_uuid=project_uuid, name=group_name).first()
        r_list = Room.objects.filter(project_uuid=project_uuid, lock_group_uuid=group.uuid)[6:]
    else:
        r_list = Room.objects.filter(project_uuid=project_uuid, lock_group_uuid="")[6:]
        #print(r_list)
    return render (request, "web/rooms-by-project/rooms-list2-cards.html", {"room_list": r_list,})

@group_required("admins", "projects")
def rooms2_get_card(request):
    item = get_or_none(Room, get_param(request.GET, "obj_id"))
    return render (request, "web/rooms-by-project/room-card2.html", {"item": item})


def get_rooms_for_project(project, name=""):
    """Return the Rooms 2 groups for an explicitly selected project."""
    item_list = {}
    for group in LockGroup.objects.filter(project_uuid=project.uuid):
        kwargs = {'project_uuid': project.uuid, 'lock_group_uuid': group.uuid}
        if name:
            kwargs['alias__icontains'] = name
        rooms = Room.objects.filter(**kwargs)
        item_list[group.name] = [rooms[:6], len(rooms)]

    kwargs = {'project_uuid': project.uuid, 'lock_group_uuid': ''}
    if name:
        kwargs['alias__icontains'] = name
    rooms = Room.objects.filter(**kwargs).order_by('order')
    item_list['-'] = [rooms[:6], len(rooms)]
    return item_list


def get_rooms2_admin_recent_projects(request):
    """Return the projects most recently opened in Rooms 2 by this browser."""
    project_uuids = request.session.get('rooms2_admin_recent_projects', [])
    projects_by_uuid = {
        project.uuid: project
        for project in Project.objects.filter(uuid__in=project_uuids).select_related('company')
    }
    return [projects_by_uuid[uuid] for uuid in project_uuids if uuid in projects_by_uuid]


def remember_rooms2_admin_project(request, project_uuid):
    project_uuids = request.session.get('rooms2_admin_recent_projects', [])
    project_uuids = [uuid for uuid in project_uuids if uuid != project_uuid]
    request.session['rooms2_admin_recent_projects'] = [project_uuid] + project_uuids[:4]


@group_required("admins")
def rooms2_admin_projects(request):
    return render(request, "web/rooms2-admin/projects.html", {
        'projects': get_rooms2_admin_recent_projects(request),
        'active': 'rooms2',
    })


@group_required("admins")
def rooms2_admin_projects_search(request):
    name = get_param(request.GET, 'project_search_name').strip()
    projects = Project.objects.filter(name__icontains=name).select_related('company')[:15] if len(name) >= 3 else []
    return render(request, "web/rooms2-admin/projects-list.html", {
        'projects': projects,
        'searching': True,
        'minimum_characters': len(name) < 3,
    })


@group_required("admins")
def rooms2_admin_by_project(request, project_uuid):
    project = get_or_none(Project, project_uuid, 'uuid')
    if project is None:
        return render(request, 'error_exception.html', {'exc': 'Project not found'})
    remember_rooms2_admin_project(request, project.uuid)
    name = get_session(request, 'rooms2_admin_search_name')
    return render(request, "web/rooms2-admin/rooms2.html", {
        'item_list': get_rooms_for_project(project, name),
        'project': project,
        'active': 'rooms2',
    })


@group_required("admins")
def rooms2_admin_search_by_project(request, project_uuid):
    project = get_or_none(Project, project_uuid, 'uuid')
    if project is None:
        return HttpResponse('Project not found', status=404)
    set_session(request, 'rooms2_admin_search_name')
    name = get_session(request, 'rooms2_admin_search_name')
    return render(request, "web/rooms2-admin/rooms-list2.html", {
        'item_list': get_rooms_for_project(project, name),
        'project': project,
    })


@group_required("admins")
def rooms2_admin_room_list(request, project_uuid):
    project = get_or_none(Project, project_uuid, 'uuid')
    if project is None:
        return HttpResponse('Project not found', status=404)
    return render(request, 'web/rooms2-admin/rooms-list2.html', {
        'item_list': get_rooms_for_project(project, get_session(request, 'rooms2_admin_search_name')),
        'project': project,
    })


@group_required("admins")
def rooms2_admin_room_form(request, project_uuid):
    """Open the standard room editor, constrained to the selected project."""
    project = get_or_none(Project, project_uuid, 'uuid')
    if project is None:
        return HttpResponse('Project not found', status=404)

    room_id = get_param(request.GET, 'obj_id')
    if room_id:
        obj = get_or_none(Room, room_id)
        if obj is None or obj.project_uuid != project.uuid:
            return HttpResponse('Room not found', status=404)
    else:
        obj = Room.objects.create(uuid=new_ui_slug(Room), project_uuid=project.uuid)

    return render(request, 'web/rooms/room-form.html', {
        'obj': obj,
        'project': project,
        'group_list': LockGroup.objects.filter(project_uuid=project.uuid),
        'rooms2_admin': True,
    })


@group_required("admins")
def rooms2_admin_room_remove(request, project_uuid):
    project = get_or_none(Project, project_uuid, 'uuid')
    room = get_or_none(Room, get_param(request.GET, 'obj_id'))
    if project is None:
        return HttpResponse('Project not found', status=404)
    if room is None or room.project_uuid != project.uuid:
        return HttpResponse('Room not found', status=404)

    lock_list = Lock.get_locks_by_room(room)
    room.unassign_locks(lock_list)
    room.delete()
    return render(request, 'web/rooms2-admin/rooms-list2.html', {
        'item_list': get_rooms_for_project(project, get_session(request, 'rooms2_admin_search_name')),
        'project': project,
    })


@group_required("admins")
def rooms2_admin_get_all_cards(request, project_uuid):
    project = get_or_none(Project, project_uuid, 'uuid')
    if project is None:
        return HttpResponse('Project not found', status=404)
    group_name = get_param(request.GET, 'group')
    try:
        offset = max(0, int(get_param(request.GET, 'offset', '6')))
    except (TypeError, ValueError):
        offset = 6
    # Do not allow this endpoint to be used to request an arbitrarily large
    # response.  Fetch one extra row to know whether to keep the button.
    page_size = 20
    name = get_session(request, 'rooms2_admin_search_name')
    if group_name == '-':
        rooms = Room.objects.filter(project_uuid=project.uuid, lock_group_uuid='')
    else:
        group = LockGroup.objects.filter(project_uuid=project.uuid, name=group_name).first()
        rooms = Room.objects.filter(project_uuid=project.uuid, lock_group_uuid=group.uuid) if group else Room.objects.none()
    if name:
        rooms = rooms.filter(alias__icontains=name)
    rooms = list(rooms.order_by('order')[offset:offset + page_size + 1])
    return render(request, "web/rooms2-admin/rooms-list2-cards.html", {
        'room_list': rooms[:page_size],
        'has_more': len(rooms) > page_size,
        'next_offset': offset + page_size,
        'target': get_param(request.GET, 'target'),
        'group_name': group_name,
        'project': project,
    })


@group_required("admins")
def rooms2_admin_get_card(request, project_uuid):
    project = get_or_none(Project, project_uuid, 'uuid')
    item = get_or_none(Room, get_param(request.GET, 'obj_id'))
    if project is None or item is None or item.project_uuid != project.uuid:
        return HttpResponse('Room not found', status=404)
    return render(request, "web/rooms2-admin/room-card2.html", {'item': item})
