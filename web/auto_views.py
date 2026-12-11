from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from padword.commons import get_or_none_str, set_obj_field, show_exc, create_obj_str, is_protected_generic_target
from padword.decorators import ajax_login_required, is_project_manager_admin

#import logging
#logger = logging.getLogger(__name__)


@ajax_login_required
def autosave_field(request):
    try:
        app = request.GET["model_name"].split(".")[0]
        if is_protected_generic_target(app):
            return HttpResponseForbidden("Autosave is not allowed for authentication or session models.")
        model = request.GET["model_name"].split(".")[1]
        obj_id = request.GET["obj_id"]

        lang = request.GET['lang'] if 'lang' in request.GET else request.LANGUAGE_CODE
        lang = lang.split('-')[0]
        field = request.GET["field"]
        try:
            reffield = request.GET["ref_field"]
        except:
            reffield = "pk"
        try:
            value = request.GET["value"]
        except:
            value = request.GET.getlist("value[]")

        obj = get_or_none_str(app, model, obj_id, field=reffield)
        if "lang" in request.GET: 
            try:
                value_json = json.loads(getattr(obj,field))
            except Exception as e:
                value_json = {}
            value_json[lang.upper()] = value
            value = json.dumps(value_json)

        if obj != None:
            set_obj_field(obj, field, value)
            obj.save()
            return HttpResponse("Saved!")
        return HttpResponse("Not saved, object not found!")
    except Exception as e:
        #logger.error("[autosave_field]: %s" % e)
        print(show_exc(e))
        return render(request, 'simple-error-plane.html', {'msg': str(e)})
        return render(request, 'simple-error.html', {'msg': str(e)})

@ajax_login_required
def autosave_fields(request):
    try:
        app = request.GET["model_name"].split(".")[0]
        if is_protected_generic_target(app):
            return HttpResponseForbidden("Autosave is not allowed for authentication or session models.")
        model = request.GET["model_name"].split(".")[1]
        obj_id = request.GET["obj_id"] if "obj_id" in request.GET else ""

        fields = []
        for key in request.GET:
            if "field_" in key:
                fields.append(key.split("_",1)[1])

        if obj_id == "":
            obj = create_obj_str(app, model)
        else:
            obj = get_or_none_str(app, model, obj_id, field="pk")

        for field in fields:
            value = request.GET[f"field_{field}"]
            set_obj_field(obj, field, value)
        obj.save()
        return HttpResponse("Saved!")
    except Exception as e:
        print(show_exc(e))
        return HttpResponse("Not saved, some error is happened!")

@ajax_login_required
def autoremove_obj(request):
    try:
        app = request.GET["model_name"].split(".")[0]
        if is_protected_generic_target(app):
            return HttpResponseForbidden("Deletion is not allowed for authentication or session models.")
        model = request.GET["model_name"].split(".")[1]
        obj_id = request.GET["obj_id"]

        # The generic endpoint must enforce the policy itself: hiding a button
        # is not enough because this URL can be called directly.
        is_manager_admin = request.user.groups.filter(
            name__in=("project_manager_admin", "manager_admin")
        ).exists()
        protected_for_supervisor = (app, model) in {("web", "project"), ("web", "lock")}
        protected_for_manager_admin = (app, model) == ("web", "company")
        if ((protected_for_supervisor
                and is_project_manager_admin(request.user)
                and not request.user.groups.filter(name='admins').exists())
                or (protected_for_manager_admin and is_manager_admin)):
            return HttpResponse("Deletion is not permitted.", status=403)

        obj = get_or_none_str(app, model, obj_id)
        if obj != None:
            obj.delete()
            return HttpResponse("")
        return HttpResponse("Not deleted, object not found!")
    except Exception as e:
        #logger.error("[autoremove_obj] %s" % e)
        return render(request, 'simple-error.html', {'msg': str(e)})


