from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render, redirect
from django.utils.translation import ugettext_lazy as _ 

from padword.commons import show_exc, get_or_none, get_param, new_ui_slug, translate, set_session, get_random_str
from padword.decorators import group_required, is_project_manager_admin
from .models import *
from .models_lock import *
from .lock_lib import ShLock

import requests, time, datetime, hashlib, json


'''
    Lock groups
'''
def get_lock_group_items(request, project):
    kwargs = {'project_uuid': project.uuid}

    if "lock_group_search_name" in request.session and request.session["lock_group_search_name"] != "":
        kwargs["name__icontains"] = request.session["lock_group_search_name"]

    return LockGroup.objects.filter(**kwargs)
    #return LockGroup.objects.filter(**kwargs) if len(kwargs) > 0 else LockGroup.objects.all()

def get_context(request, project):
    #group_items = LockGroup.list_group_not_assigned(project.lock_access_token)
    lg_list = LockGroup.list_group_not_assigned(project)
    group_items = sorted(lg_list, key=lambda x: x["groupName"].lower())
    items = get_lock_group_items(request, project)
    return {'items':items, 'group_items': group_items, 'project': project}

@group_required("admins")
#def locks_groups(request):
def locks_groups_by_project(request, project_id):
    try:
        project = get_or_none(Project, project_id)
        context = get_context(request, project)
        return render (request, "web/locks-groups/locks-groups.html", context)
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def lock_group_search(request):
    try:
        project = get_or_none(Project, request.GET["project_id"])
        set_session(request, "lock_group_search_name")
        context = get_context(request, project)
        return render(request, "web/locks-groups/lock-group-list.html", context)
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def lock_group_form(request):
    obj_id = get_param(request.GET, "obj_id")
    project_uuid = get_param(request.GET, "project_uuid")
    #obj = get_or_none(LockGroup, obj_id) if obj_id != "" else LockGroup.objects.create(uuid = new_ui_slug(LockGroup), project_uuid=project_uuid)
    if obj_id != "":
        obj = get_or_none(LockGroup, obj_id)
        edit = True
    else:
        obj = LockGroup.objects.create(uuid = new_ui_slug(LockGroup), project_uuid=project_uuid)
        edit = False
    return render(request, "web/locks-groups/lock-group-form.html", {'obj': obj, 'edit': edit})

@group_required("admins")
def lock_group_save(request):
    try:
        value = get_param(request.POST, "name")
        project_uuid = get_param(request.POST, "project_uuid")
        obj_id = get_param(request.POST, "obj_id")
        order = get_param(request.POST, "order")

        project = get_or_none(Project, project_uuid, "uuid")
        obj = get_or_none(LockGroup, obj_id)

        if obj != None and project != None:
            obj.order = order
            if obj.name != value:
                obj.name = value
                obj.remote_name = "{} {}".format(project.name, value)
                obj.project_uuid = project_uuid
                obj.save()
                remote_id = obj.create_lock_group()
                if not "Error" in str(remote_id):
                    obj.remote_id = remote_id
            obj.save()
        context = get_context(request, project)
        return render(request, "web/locks-groups/lock-group-list.html", context)
    except Exception as e:
        print(e)
        return HttpResponse("Error: {}".format(show_exc(e)))

@group_required("admins")
def lock_group_add(request):
    try:
        project_uuid = get_param(request.GET, "project_uuid")
        remote_id = get_param(request.GET, "obj_id")
        name = get_param(request.GET, "name")

        project = get_or_none(Project, project_uuid, "uuid")
        if project != None:
            obj = LockGroup.objects.create(uuid=new_ui_slug(LockGroup), project_uuid=project_uuid)
            obj.name = name.replace(project.name, "")
            obj.remote_name = name
            obj.remote_id = remote_id
            obj.save()
        context = get_context(request, project)
        return render(request, "web/locks-groups/lock-group-list.html", context)
    except Exception as e:
        print(e)
        return HttpResponse("Error: {}".format(show_exc(e)))

@group_required("admins")
def lock_group_remove(request):
    if is_project_manager_admin(request.user) and not request.user.groups.filter(name='admins').exists():
        return HttpResponseForbidden(_('Project supervisors cannot delete lock groups.'))
    obj = get_or_none(LockGroup, request.GET["obj_id"]) if "obj_id" in request.GET else None
    if obj != None:
        Room.objects.filter(lock_group_uuid=obj.uuid).update(lock_group_uuid='')
        project = obj.project
        obj.delete_lock_group()
        obj.delete()
    context = get_context(request, project)
    return render (request, "web/locks-groups/lock-group-list.html", context)

@group_required("admins")
def lock_group_remove_by_id(request):
    if is_project_manager_admin(request.user) and not request.user.groups.filter(name='admins').exists():
        return HttpResponseForbidden(_('Project supervisors cannot delete lock groups.'))
    try:
        group_id = get_param(request.GET, "group_id")
        project = get_or_none(Project, request.GET["project_uuid"], "uuid")
        err = json.load(LockGroup.delete_group_by_id(group_id, project))
        msg = err["errmsg"] if int(err["errcode"]) != 0 else ""
    except Exception as e:
        print(e)
        msg = e

    context = get_context(request, project)
    context["msg"] = msg
    return render (request, "web/locks-groups/lock-group-list.html", context)

