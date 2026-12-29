from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.debug import sensitive_post_parameters
from padword.commons import get_or_none_str, set_obj_field, show_exc, get_or_none, is_protected_generic_target
from padword.decorators import ajax_login_required
from padword.project_autosave import authorize_project_autosave
from .models import Category, Item
import json, time

#import logging
#logger = logging.getLogger(__name__)


@ajax_login_required
@require_GET
def autosave_field(request):
    try:
        app = request.GET["model_name"].split(".")[0]
        if is_protected_generic_target(app):
            return HttpResponseForbidden("Autosave is not allowed for authentication or session models.")
        model = request.GET["model_name"].split(".")[1]
        if app == "contents" and model == "category":
            return (category_autosave_field(request))
        else:
            lang = request.GET['lang'] if 'lang' in request.GET else request.LANGUAGE_CODE
            lang = lang.split('-')[0]
            obj_id = request.GET["obj_id"]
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

@require_POST
@ajax_login_required
@csrf_protect
@sensitive_post_parameters('value')
def autosave_field_post(request):
    try:
        app = request.POST["model_name"].split(".")[0]
        if is_protected_generic_target(app):
            return HttpResponseForbidden("Autosave is not allowed for authentication or session models.")
        model = request.POST["model_name"].split(".")[1]
        if app == "contents" and model == "category":
            return (category_autosave_field(request))
        else:
            lang = request.POST['lang'] if 'lang' in request.POST else request.LANGUAGE_CODE
            lang = lang.split('-')[0]
            obj_id = request.POST["obj_id"]
            field = request.POST["field"]
            try:
                reffield = request.POST["ref_field"]
            except:
                reffield = "pk"
            try:
                value = request.POST["value"]
            except:
                value = request.POST.getlist("value[]")

            obj = get_or_none_str(app, model, obj_id, field=reffield)
            authorize_project_autosave(request, app, model, obj, {field: value})
            if "lang" in request.POST: 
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


def category_autosave_field(request):
    try:
        params = request.POST if request.method == 'POST' else request.GET
        obj_id = params["obj_id"]
        field = params["field"]
        lang = params.get('lang', request.LANGUAGE_CODE)
        lang = lang.split('-')[0]

        try:
            reffield = params["ref_field"]
        except:
            reffield = "pk"
        try:
            value = params["value"]
        except:
            value = params.getlist("value[]")

        obj = get_or_none(Category, obj_id, field=reffield)
        authorize_project_autosave(request, 'contents', 'category', obj, {field: value})
        if field in ["name", "description"]:
            try:
                value_json = json.loads(getattr(obj,field))
            except:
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
        return HttpResponse(show_exc(e))

