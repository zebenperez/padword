import json

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from padword.commons import get_or_none_str, set_obj_field, show_exc, create_obj_str
from padword.decorators import ajax_login_required
from padword.project_autosave import authorize_project_autosave

#import logging
#logger = logging.getLogger(__name__)


@ajax_login_required
def autosave_field(request):
    try:
        app = request.GET["model_name"].split(".")[0]
        if app.strip().casefold() in {
            "auth", "admin", "sessions", "authtoken", "contenttypes", "token_blacklist",
        }:
            return HttpResponseForbidden("Autosave is not allowed for authentication models.")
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
        authorize_project_autosave(request, app, model, obj, {field: value})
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
    except (Http404, PermissionDenied):
        raise
    except Exception as e:
        #logger.error("[autosave_field]: %s" % e)
        print(show_exc(e))
        return render(request, 'simple-error-plane.html', {'msg': str(e)})
        return render(request, 'simple-error.html', {'msg': str(e)})

@ajax_login_required
def autosave_fields(request):
    try:
        app = request.GET["model_name"].split(".")[0]
        if app.strip().casefold() in {
            "auth", "admin", "sessions", "authtoken", "contenttypes", "token_blacklist",
        }:
            return HttpResponseForbidden("Autosave is not allowed for authentication models.")
        model = request.GET["model_name"].split(".")[1]
        obj_id = request.GET["obj_id"] if "obj_id" in request.GET else ""

        fields = {key[6:]: request.GET[key] for key in request.GET if key.startswith('field_')}
        creating = obj_id == ''
        obj = None if creating else get_or_none_str(app, model, obj_id, field='pk')
        authorize_project_autosave(request, app, model, obj, fields, creating=creating)
        if creating:
            obj = create_obj_str(app, model)

        for field, value in fields.items():
            set_obj_field(obj, field, value)
        obj.save()
        return HttpResponse("Saved!")
    except (Http404, PermissionDenied):
        raise
    except Exception as e:
        print(show_exc(e))
        return HttpResponse("Not saved, some error is happened!")

