from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from padword.commons import get_or_none_str, set_obj_field, show_exc, get_or_none
from padword.decorators import ajax_login_required
from padword.project_autosave import authorize_project_autosave
from .models import Category, Item
import json, time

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
        if model == "category":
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

@csrf_exempt
@ajax_login_required
def autosave_field_post(request):
    try:
        app = request.POST["model_name"].split(".")[0]
        if app.strip().casefold() in {
            "auth", "admin", "sessions", "authtoken", "contenttypes", "token_blacklist",
        }:
            return HttpResponseForbidden("Autosave is not allowed for authentication models.")
        model = request.POST["model_name"].split(".")[1]
        if model == "category":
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
        obj_id = request.GET["obj_id"]
        field = request.GET["field"]
        app = request.GET["model_name"].split(".")[0]
        lang = request.GET['lang'] if 'lang' in request.GET else request.LANGUAGE_CODE
        lang = lang.split('-')[0]

        try:
            reffield = request.GET["ref_field"]
        except:
            reffield = "pk"
        try:
            value = request.GET["value"]
        except:
            value = request.GET.getlist("value[]")

        obj = get_or_none(Category, obj_id, field=reffield)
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
    except Exception as e:
        #logger.error("[autosave_field]: %s" % e)
        print(show_exc(e))
        return HttpResponse(show_exc(e))

