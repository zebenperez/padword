from django.http import Http404, HttpResponse, JsonResponse
from django.contrib.auth.decorators import login_required
from django.core import serializers
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render, redirect
from django.utils.translation import ugettext_lazy as _ 
from django.db.models import Q
from django.views.decorators.http import require_POST
import datetime, csv

from .models import *
from .wristband_models import WristbandAccessZone, WristbandBackup
from .wristband_lib import close_band_by_regime_and_soft_remove
from web.lock_lib import ShLock
from padword.commons import show_exc, get_or_none, get_float, new_ui_slug, translate, user_in_group, get_param, reverse_cardkey
from padword.commons import get_session, set_session, get_int, get_today_ini, get_today_end
from padword.decorators import group_required
from padword.project_access import active_project, authorized_projects, object_or_404, project_object_or_404
from bookings.models import GuestUser
from connector.models import ProjectCarUser
from vehicle_access.models import PlateType
import web.models as webmod 

ITEMS_PER_PAGE=5


def _authorized_guest(request, guest_id):
    return project_object_or_404(Guest, guest_id, authorized_projects(request.user), 'project_id')


def _guest_related_object(request, model, pk):
    obj = object_or_404(model, pk)
    if obj.guest_id is None or not authorized_projects(request.user).filter(uuid=obj.guest.project_id).exists():
        raise Http404
    return obj


def _check_guest_lock_credentials(guest):
    lock_ids = set(guest.keycodes.exclude(lock_id=None).values_list('lock_id', flat=True))
    lock_ids.update(guest.keycards.exclude(lock_id=None).values_list('lock_id', flat=True))
    if lock_ids and Lock.objects.filter(pk__in=lock_ids, project_uuid=guest.project_id).count() != len(lock_ids):
        raise Http404


@group_required("admins")
def index(request):
    try:
        guests = Guest.objects.all()
        registers = [{'name':comp.name,'surname':comp.surname} for comp in guests]

        return JsonResponse({'results':registers, 'error':0})
        #return JsonResponse({'results':serializers.serialize("json", companies, fields=('uuid','name')), 'error':0})
    except Exception as e:
        return JsonResponse({'results':[], 'error':1, 'error-msg':show_exc(e)})

'''
    Guests
'''
#def get_guest_items(request, ini=0, end=ITEMS_PER_PAGE):
#    filters_to_search = ["name__icontains", "room", "surname__icontains", "email__icontains", "mobile__icontains"]
#    search_value = request.session["guest_search_name"] if "guest_search_name" in request.session else ""
#    project_uuid = request.session["guest_search_project"] if "guest_search_project" in request.session else ""
#    #project_uuid = request.session["project_uuid"] if "project_uuid" in request.session else ""
#
#    full_query = Q()
#    if search_value != "":
#        for myfilter in filters_to_search:
#            full_query |= Q(**{myfilter: search_value})
#        #projects_uuid = [item.uuid for item in webmod.Project.objects.filter(name__icontains = search_value)]
#        #full_query |= Q(**{'project_id__in': projects_uuid})
#        rooms_number = [item.number for item in webmod.Room.objects.filter(alias__icontains = search_value)]
#        full_query |= Q(**{'room__in': rooms_number})
#    if project_uuid != "":
#        full_query &= Q(**{'project_id': project_uuid})
#
#    items = Guest.objects.filter(full_query) if len(full_query) > 0 else Guest.objects.all()
#    #items = Guest.objects.filter(deleted=0).filter(full_query) if len(full_query) > 0 else Guest.objects.filter(deleted=0)
#    return items[ini:end], items.count()
#    #return Guest.objects.filter(full_query) if len(full_query) > 0 else Guest.objects.all()

def get_guest_items(request, deleted="", *, project=None):
    filters_to_search = ["name__icontains", "surname__icontains", "email__icontains", "mobile__icontains"]
    search_value = request.session["gs_name"] if "gs_name" in request.session else ""
    room_value = request.session["gs_room"] if "gs_room" in request.session else ""
    lang_value = request.session["gs_lang"] if "gs_lang" in request.session else ""
    ext_id_value = request.session["gs_ext_id"] if "gs_ext_id" in request.session else ""
    ini_date = request.session["gs_ini_date"] if "gs_ini_date" in request.session else ""
    end_date = request.session["gs_end_date"] if "gs_end_date" in request.session else ""
    ini_date_end = request.session["gs_ini_date_end"] if "gs_ini_date_end" in request.session else ""
    end_date_end = request.session["gs_end_date_end"] if "gs_end_date_end" in request.session else ""
    project_uuid = project.uuid if project is not None else request.session.get("gs_project", "")

    ini_date = f'{ini_date} 00:00:00' if ini_date != "" else ""
    end_date = f'{end_date} 23:59:59' if end_date != "" else ""
    ini_date_end = f'{ini_date_end} 00:00:00' if ini_date_end != "" else ""
    end_date_end = f'{end_date_end} 23:59:59' if end_date_end != "" else ""

    full_query = Q()
    if search_value != "":
        for myfilter in filters_to_search:
            full_query |= Q(**{myfilter: search_value})
    if room_value != "":
        if project_uuid != "":
            rooms_number = [item.number for item in webmod.Room.objects.filter(alias__icontains=room_value, project_uuid=project_uuid)]
        else:
            rooms_number = [item.number for item in webmod.Room.objects.filter(alias__icontains = room_value)]
        full_query &= (Q(**{'room__in': rooms_number}) | Q(**{'room__contains': room_value}))
    if lang_value != "":
        full_query &= Q(**{'language__in': lang_value})
    if ext_id_value != "":
        full_query &= Q(**{'ext_id': ext_id_value})
    if ini_date != "":
        full_query &= Q(**{'check_in__gte': ini_date})
    if end_date != "":
        full_query &= Q(**{'check_in__lte': end_date})
    if ini_date_end != "":
        full_query &= Q(**{'check_out__gte': ini_date_end})
    if end_date_end != "":
        full_query &= Q(**{'check_out__lte': end_date_end})
    if project_uuid != "":
        full_query &= Q(**{'project_id': project_uuid})
    if deleted != "":
        full_query &= Q(**{'deleted': deleted})

    items = Guest.objects.filter(full_query).order_by("check_in") if len(full_query) > 0 else Guest.objects.all().order_by("check_in")
    return items, items.count()

@group_required("admins")
def guests(request):
    try:
        request.session["project_uuid"] = ""
        if "gs_ini_date" not in request.session:
            request.session["gs_ini_date"] = datetime.datetime.now().strftime('%Y-%m-%d')
        if "gs_end_date" not in request.session:
            end_date = datetime.datetime.now() + datetime.timedelta(days=7)
            request.session["gs_end_date"] = end_date.strftime('%Y-%m-%d')
           
        #items, total_count = get_guest_items(request)
        #total_count = items.count()
        items = []
        total_count = 0

        project_list = Project.objects.filter(active=1).order_by('name')
        context = {
            'total_items': total_count, 
            'items': items, 
            'index': ITEMS_PER_PAGE, 
            'project_list': project_list, 
            'active': 'guests'
        }
        #context = {'total_items': total_count, 'items': items[0:ITEMS_PER_PAGE], 'page': 0}
        return render (request, "guest/guests.html", context)
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})
        #return JsonResponse({'results':[], 'error':1, 'error-msg':show_exc(e)})

@group_required("admins")
def guest_search(request):
    try:
        set_session(request, "gs_name")
        set_session(request, "gs_room")
        set_session(request, "gs_lang")
        set_session(request, "gs_ext_id")
        set_session(request, "gs_ini_date")
        set_session(request, "gs_end_date")
        set_session(request, "gs_ini_date_end")
        set_session(request, "gs_end_date_end")
        set_session(request, "gs_project")
        items, total_count = get_guest_items(request)

        context = {'total_items': total_count, 'items': items, 'index': ITEMS_PER_PAGE}
        #context = {'total_items': items.count(), 'items': items[0:ITEMS_PER_PAGE], 'page': 0}
        context["project_uuid"] = get_param(request.GET, "project_uuid")
        return render(request, "guest/guest-list.html", context)
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

#DEPRECATED
@group_required("admins")
def guest_page(request):
    try:
        #set_session(request, "guest_search_name")
        page = get_param(request.GET, "page", 0)
        ini = int(page)*ITEMS_PER_PAGE
        end = ini+ITEMS_PER_PAGE
        items, total_count = get_guest_items(request, ini, end)

        context = {'total_items': total_count, 'items': items, 'index': end}
        #context = {'total_items': items.count(), 'items': items[ini:end], 'page': page, 'hide_btn': hide_btn}
        context["project_uuid"] = get_param(request.GET, "project_uuid")
        return render(request, "guest/guest-page.html", context)
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def guest_form(request):
    try:
        date = datetime.datetime.now().replace(hour=12, minute=00)
        if "obj_id" in request.GET:
            obj = get_or_none(Guest, request.GET["obj_id"])  
        else: 
            obj = Guest.objects.create(
                UUID=new_ui_slug(Guest, "UUID"),
                check_in=date,
                check_out=date + datetime.timedelta(days=1),
            )
        regime_list = [item.regime for item in obj.project.regimes.all()]
        return render(request, "guest/guest-form.html", {'obj': obj, 'temp_range': range(16,26), 'regime_list': regime_list,})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
def guest_details(request, obj_id="", current_tab=""):
    try:
        date = datetime.datetime.now().replace(hour=12, minute=00)
        obj = (
            Guest.objects.create(
                UUID=new_ui_slug(Guest, "UUID"),
                check_in=date,
                check_out=date + datetime.timedelta(days=1),
            )
            if obj_id == ""
            else get_or_none(Guest, obj_id)
        )
        regime_list = [item.regime for item in obj.project.regimes.all()]
        guest_type_list = GuestType.objects.filter(project_uuid = obj.project_id)
        #card = obj.cards.first() if obj.cards.count() > 0 else GuestCard.objects.create(guest=obj)
        #stripe = obj.stripes.first() if obj.stripes.count() > 0 else GuestStripe.objects.create(guest=obj)
        context = {
            'obj':obj, 
            'temp_range':range(16,26), 
            'regime_list':regime_list, 
            'guest_type_list':guest_type_list, 
            'access_zones': WristbandAccessZone.objects.filter(project_uuid=obj.project_id),
            'card':obj.card, 
            'current_tab':current_tab, 
            'stripe':obj.stripe
        }
        return render(request, "guest/guest-details.html", context)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


#@group_required("admins")
#def guest_form_simple(request):
#    try:
#        date = datetime.datetime.now().replace(hour=12, minute=00)
#        obj = get_or_none(Guest, request.GET["obj_id"]) if "obj_id" in request.GET else Guest.objects.create(UUID = new_ui_slug(Guest), check_in = date, check_out = date)
#        return render(request, "guest/guest-form-simple.html", {'obj': obj,})
#    except Exception as e:
#        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins")
#def guest_remove(request, obj_id):
def guest_remove(request):
    obj = get_or_none(Guest, request.GET["obj_id"]) if "obj_id" in request.GET else None
    project_uuid = obj.project_id
    if obj != None:
        GuestUser.delete_by_guest(obj.UUID)
        obj.delete_all()
    items, total_count = get_guest_items(request)
    context = {'total_items': total_count, 'items': items, 'index': ITEMS_PER_PAGE, 'project_uuid': project_uuid}
    return render(request, "guest/guest-list.html", context)

    #return redirect(guests)

    #project_uuid = request.GET["project_uuid"] if "project_uuid" in request.GET else None
    #obj = get_or_none(Guest, request.GET["obj_id"]) if "obj_id" in request.GET else None
    #if obj != None:
    #    GuestUser.delete_by_guest(obj.UUID)
    #    obj.delete_all()
        #obj.remove_all_key_codes()
        #obj.remove_all_key_cards()
        #obj.delete()

    #items = Guest.objects.all() if project_uuid == None else Guest.objects.filter(project_id=project_uuid)
    #items, total_count = get_guest_items(request)
    #return render(request, "guest/guest-list.html", {'items':items, 'project_uuid': project_uuid})

@group_required("admins")
def guest_soft_remove(request, obj_id):
    obj = get_or_none(Guest, obj_id) 
    if obj != None:
        GuestUser.delete_by_guest(obj.UUID)
        obj.delete_soft()
    return redirect(guests)

    #project_uuid = request.GET["project_uuid"] if "project_uuid" in request.GET else None
    #obj = get_or_none(Guest, request.GET["obj_id"]) if "obj_id" in request.GET else None
    #if obj != None:
    #    GuestUser.delete_by_guest(obj.UUID)
    #    obj.delete_soft()
        #obj.remove_all_key_codes()
        #obj.remove_all_key_cards()
        #obj.deleted = 1
        #obj.save()

    #items, total_count = get_guest_items(request)
    #return render(request, "guest/guest-list.html", {'items':items, 'project_uuid': project_uuid})

#@group_required("admins","projects")
#def guest_pagination(request):
#    try:
#        set_session(request, "guest_search_name")
#        page = get_param(request.GET, "s-page", "0")
#        items = get_guest_items(request)
#
#        context = {}
#        context['total_items'] = items.count()
#        context['items'] = items[int(page)*ITEMS_PER_PAGE:(int(page) + 1)*ITEMS_PER_PAGE]
#        context['page'] = page 
#        return render(request, "guest/guest-page.html", context)
#    except Exception as e:
#        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins","projects")
def guest_update_code(request):
    guest = _authorized_guest(request, request.GET.get('obj_id'))
    _check_guest_lock_credentials(guest)
    try:
        err = guest.change_all_key_code(guest.mobile_to_code())
        return render(request, "guest/keys/guest-keys.html", {'obj': guest, "err": err})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})


#@group_required("admins","projects")
#def guest_save_date(request):
#    try:
#        err = ""
#        guest = get_or_none(Guest, request.GET["obj_id"]) 
#        if guest == None:
#            return render(request, "error_exception.html", {'exc': _('Guest not found!')})
#
#        field = request.GET["field"]
#        value = request.GET["value"]
#        val = ""
#        if "-" in value:
#            val = datetime.datetime.strptime("{} {}".format(value, getattr(guest, field).strftime('%H:%M')), '%Y-%m-%d %H:%M')
#        if ":" in value:
#            val = datetime.datetime.strptime("{} {}".format(getattr(guest, field).strftime('%Y-%m-%d'), value), '%Y-%m-%d %H:%M')
#        setattr(guest, field, val)
#
#        guest.save()
#        guest.change_all_key_code_date()
#        guest.change_all_key_card_date()
#        #return HttpResponse("")
#        return render(request, "guest/guest-details-tabs.html", {'obj': guest, 'temp_range': range(16,26)})
#    except Exception as e:
#        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins","projects")
def guest_save_date(request):
    guest = _authorized_guest(request, request.GET.get('obj_id'))
    _check_guest_lock_credentials(guest)
    try:
        check_in = get_param(request.GET, "check_in")
        check_in_time = get_param(request.GET, "check_in_time")
        check_out = get_param(request.GET, "check_out")
        check_out_time = get_param(request.GET, "check_out_time")
        show_admin = get_param(request.GET, "show_admin")

        c_in = datetime.datetime.strptime("{} {}".format(check_in, check_in_time), '%Y-%m-%d %H:%M')
        c_out = datetime.datetime.strptime("{} {}".format(check_out, check_out_time), '%Y-%m-%d %H:%M')
        if c_out < c_in:
            return render(request, "error_exception.html", {'exc': _('Checkout can not be less than checkin!')})

        guest.check_in = c_in
        guest.check_out = c_out
        guest.save()
        guest.change_all_key_code_date()
        guest.change_all_key_card_date()
        return render(request, "guest/guest-details-tabs.html", {'obj': guest, 'temp_range': range(16,26), 'show_admin': show_admin})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins","projects")
def guest_save_room(request):
    guest = _authorized_guest(request, request.GET.get('obj_id'))
    _check_guest_lock_credentials(guest)
    try:
        err = ""

        value = request.GET["value"]
        if value == "":
            guest.room = value
            guest.save()
            guest.remove_all_key_codes()
            guest.remove_all_key_cards()
            guest.remove_all_sensibo_devices()
        else:
            err = guest.change_room(value)
            guest.change_sensibo_devices(value)
        return render(request, "guest/guest-details-tabs.html", {'obj': guest, 'temp_range': range(16,26), 'err': err})
        #return render(request, "guest/keys/guest-keys.html", {'obj': guest, "err": err})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_room_autocomplete(request):
    guest = _authorized_guest(request, request.GET.get('obj_id'))
    try:
        value = get_param(request.GET, "value")
        items = []
        if value != "":
            items = webmod.Room.objects.filter(project_uuid=guest.project_id).filter(Q(number__icontains=value) | Q(alias__icontains=value))

        return render(request, "guest/room-list.html", {'items': items, 'obj': guest, 'value':value})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_set_regime(request):
    guest = _authorized_guest(request, request.GET.get('obj_id'))
    try:
        value = get_param(request.GET, "value")
        guest.regimes.all().delete()
        if value != "":
            regime = get_or_none(Regime, value)
            gr = GuestRegime.objects.create(regime=regime, guest=guest)
        return render(request, "guest/guest-details-tabs.html", {'obj': guest, 'temp_range': range(16,26)})
        #return HttpResponse(_("Saved!"))
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_stripe_update(request):
    gs = _guest_related_object(request, GuestStripe, request.GET.get('obj_id'))
    try:
        return render(request, "guest/guest-form-card.html", {'obj': gs.guest, 'card': gs.guest.card, 'stripe': gs})
        #return HttpResponse(_("Saved!"))
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})


'''
    Guests by projects
'''
def delete_expired(project):
    limit = datetime.datetime.now() - datetime.timedelta(days=project.guest_delete)
    guest_list = Guest.objects.filter(project_id=project.uuid, deleted=0, check_out__lt=limit)
    for guest in guest_list:
        GuestUser.delete_by_guest(guest.UUID)
        guest.delete_soft()
        #guest.deleted = 1
        #guest.save()

#def get_guest_items_by_project(request, project_uuid, ini=0, end=ITEMS_PER_PAGE):
#    filters_to_search = ["name__icontains", "room", "surname__icontains", "email__icontains", "mobile__icontains"]
#    search_value = request.session["guest_search_name"] if "guest_search_name" in request.session else ""
#
#    full_query = Q()
#    if search_value != "":
#        for myfilter in filters_to_search:
#            full_query |= Q(**{myfilter: search_value})
#        rooms_number = [item.number for item in webmod.Room.objects.filter(alias__icontains = search_value)]
#        full_query |= Q(**{'room__in': rooms_number})
#
#    #items = Guest.objects.filter(project_id=project_uuid).filter(full_query)
#    items = Guest.objects.filter(project_id=project_uuid, deleted=0).filter(full_query)
#    return items[ini:end], items.count()
#    #return Guest.objects.filter(project_id=project_uuid).filter(full_query)

@group_required("projects")
def guests_by_project_page_rows(request, page=1, rows=10):
    request.session["b_page"] = page
    request.session["b_rows"] = rows
    return redirect("guests-by-project")

def init_session(request, project):
    request.session["gs_project"] = project.uuid
    if "gs_ini_date" not in request.session:
        request.session["gs_ini_date"] = datetime.datetime.now().strftime('%Y-%m-%d')
    if "gs_end_date" not in request.session:
        end_date = datetime.datetime.now() + datetime.timedelta(days=7)
        request.session["gs_end_date"] = end_date.strftime('%Y-%m-%d')
    if "b_page" not in request.session:
        request.session["b_page"] = 1
    if "b_rows" not in request.session:
        request.session["b_rows"] = 10


def guest_list_context(request, project):
    """Build the context shared by the full page and its list fragment."""
    init_session(request, project)
    items, total_count = get_guest_items(request, 0, project=project)
    paginator = Paginator(items, get_int(request.session["b_rows"]))
    page_obj = paginator.get_page(request.session["b_page"])
    return {
        'total_items': total_count,
        'items': page_obj,
        'project': project,
        'show_in_house': project.show_in_house,
        'rows': request.session["b_rows"],
        'page_url': 'guests-by-project-page-rows',
    }

@group_required("projects")
#def guests_by_project(request, page=1, rows=10):
def guests_by_project(request):
    try:
        #items = Guest.objects.filter(project_id = project.uuid)
        #delete_expired(project)
        #request.session["project_uuid"] = project.uuid
        #items, total_count = get_guest_items_by_project(request, project.uuid)

        project = get_or_none(Project, request.project_id)
        context = guest_list_context(request, project)
        limit = datetime.datetime.now() - datetime.timedelta(days=project.guest_delete)
        context.update({'limit': limit, 'active': 'guests'})

        return render (request, "guest-by-project/guests.html", context)
        #context = {'total_items': total_count, 'items': items, 'index': ITEMS_PER_PAGE, 'project': project, 'limit': limit, 'active': 'guests'}
        #print(context)
        #context = {'total_items': items.count(), 'page': 0, 'project_uuid':project.uuid, 'items': items[0:ITEMS_PER_PAGE]}
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})


@group_required("projects")
def guest_list_by_project(request):
    """Render only the guest table, for modal close and AJAX refreshes."""
    try:
        project = get_or_none(Project, request.project_id)
        return render(
            request,
            "guest-by-project/guest-list.html",
            guest_list_context(request, project),
        )
    except Exception as e:
        return render(request, 'error_exception.html', {'exc': show_exc(e)})

@group_required("projects")
def guest_search_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        request.session["gs_project"] = project.uuid
        set_session(request, "gs_name")
        set_session(request, "gs_room")
        set_session(request, "gs_lang")
        set_session(request, "gs_ext_id")
        set_session(request, "gs_ini_date")
        set_session(request, "gs_end_date")
        set_session(request, "gs_ini_date_end")
        set_session(request, "gs_end_date_end")
        return redirect("guests-by-project")

        #request.session["project_uuid"] = project.uuid
        #set_session(request, "guest_search_name")
        #items, total_count = get_guest_items_by_project(request, project.uuid)

#        items, total_count = get_guest_items(request, 0)

#        context = {'total_items': total_count, 'items': items, 'index': ITEMS_PER_PAGE}
        #context = {'total_items': items.count(), 'items': items[0:ITEMS_PER_PAGE], 'page': 0, 'project_uuid': project.uuid}
#        return render(request, "guest-by-project/guest-list.html", context)
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

#@group_required("projects")
#def guest_page_by_project(request):
#    try:
#        project = get_or_none(Project, request.project_id)
#        #set_session(request, "guest_search_name")
#        #page = get_param(request.GET, "page", 0)
#        #ini = int(page)*ITEMS_PER_PAGE
#        #end = ini+ITEMS_PER_PAGE
#        #items, total_count = get_guest_items_by_project(request, project.uuid, ini, end)
#        items, total_count = get_guest_items(request, 0)
#
#        context = {'total_items': total_count, 'items': items, 'index': end}
#        context["project_uuid"] = get_param(request.GET, "project_uuid")
#        return render(request, "guest-by-project/guest-page.html", context)
#    except Exception as e:
#        print(e)
#        return render(request, 'error_exception.html', {'exc':show_exc(e)})
#

@group_required("projects")
def guest_form_by_project(request):
    project = active_project(request)
    obj = None
    if 'obj_id' in request.GET:
        obj = object_or_404(Guest, request.GET['obj_id'], project_id=project.uuid)
    try:
        if obj is None:
            date = datetime.datetime.now().replace(hour=12, minute=00)
            obj = Guest.objects.create(
                UUID=new_ui_slug(Guest, "UUID"),
                project_id=project.uuid,
                check_in=date,
                check_out=date + datetime.timedelta(days=1),
            )
        return render(request, "guest-by-project/guest-form.html", {'obj': obj, 'project_uuid': project.uuid, 'temp_range': range(16,26)})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def guest_details_by_project(request, obj_id="", current_tab=""):
    project = active_project(request)
    obj = object_or_404(Guest, obj_id, project_id=project.uuid) if obj_id != '' else None
    try:
        if obj is None:
            date = datetime.datetime.now().replace(hour=12, minute=00)
            obj = Guest.objects.create(
                UUID=new_ui_slug(Guest, "UUID"),
                project_id=project.uuid,
                check_in=date,
                check_out=date + datetime.timedelta(days=1),
            )
        regime_list = [item.regime for item in obj.project.regimes.all()]
        guest_type_list = GuestType.objects.filter(project_uuid = obj.project_id)
        #card = obj.cards.first() if obj.cards.count() > 0 else GuestCard.objects.create(guest=obj)
        #stripe = obj.stripes.first() if obj.stripes.count() > 0 else GuestStripe.objects.create(guest=obj)
        context = {
            'obj':obj, 
            'project_uuid':project.uuid, 
            'temp_range':range(16,26), 
            'regime_list':regime_list, 
            'guest_type_list':guest_type_list, 
            'card':obj.card, 
            'current_tab': current_tab,
            'access_zones': WristbandAccessZone.objects.filter(project_uuid=obj.project_id),
            'stripe':obj.stripe
        }
        return render(request, "guest-by-project/guest-details-by-project.html", context)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def guest_remove_by_project(request):
    project = active_project(request)
    obj_id = request.GET.get('obj_id')
    obj = object_or_404(Guest, obj_id, project_id=project.uuid) if obj_id is not None else None
    if obj is not None:
        _check_guest_lock_credentials(obj)
    try:
        if obj != None:
            GuestUser.delete_by_guest(obj.UUID)
            obj.delete_all()
            #obj.remove_all_key_codes()
            #obj.remove_all_key_cards()
            #obj.delete()

        #items = get_guest_items_by_project(request, project.uuid)
        items, _ = get_guest_items(request, 0, project=project)
        return render(request, "guest-by-project/guest-list.html", {'items':items, 'project_uuid': project.uuid})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def guest_soft_remove_by_project(request, obj_id):
    project = active_project(request)
    obj = object_or_404(Guest, obj_id, project_id=project.uuid)
    _check_guest_lock_credentials(obj)
    try:
        GuestUser.delete_by_guest(obj.UUID)
        obj.delete_soft()

        return redirect(guests_by_project)
        #items, total_count = get_guest_items_by_project(request, project.uuid)
        #return render(request, "guest-by-project/guest-list.html", {'items':items, 'project_uuid': project.uuid})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def guest_soft_remove_all_by_project(request):
    try:
        project = get_or_none(Project, request.project_id)
        limit = datetime.datetime.now() - datetime.timedelta(days=project.guest_delete)
        guest_list = Guest.objects.filter(project_id=project.uuid, deleted=0, check_out__lt=limit)
        msg = ""
        for guest in guest_list:
            msg += "<br/>Deleting guest: {} {}<br/>".format(guest.name, guest.surname)
            GuestUser.delete_by_guest(guest.UUID)
            msg += guest.delete_soft()
            msg += "<br/>-- Guest deleted."
            msg += "<br/>-----------------------"

        return redirect(guests_by_project)
        #items, total_count = get_guest_items_by_project(request, project.uuid)
        #items = get_guest_items(request, 0)
        #return render(request, "guest-by-project/guest-list.html", {'items':items, 'project_uuid': project.uuid, 'msg': msg})
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("projects")
def guest_soft_remove_by_regime(request, code=""):
    try:
        project = get_or_none(Project, request.project_id)
        close_band_by_regime_and_soft_remove(project, code)
        return redirect(guests_by_project)
    except Exception as e:
        print(e)
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

'''
    Devices
'''
@group_required("admins", "projects")
def devices(request):
    try:
        if user_in_group(request.user, "projects"):
            if not hasattr(request, "project_id"):
                return render(request, "error_exception.html", {'exc': _('Project not found!')})
            project = get_or_none(Project, request.project_id)
            items = webmod.Device.by_project(project)
        elif user_in_group(request.user, "admins"):
            items = webmod.Device.objects.all()
        else:
            return render(request, "error_exception.html", {'exc': _('This user have not permission for this section!')})
        total_count = items.count()

        return render (request, "device/devices.html",{'items':items[0:20], 'page':0, 'n_items':total_count})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})
        #return JsonResponse({'results':[], 'error':1, 'error-msg':show_exc(e)})

@group_required("admins", "projects")
def device_search(request):
    try:
        filters_to_search = ["alias__icontains", "imei__icontains"]
        search_value = request.GET["s-name"] if "s-name" in request.GET else ""
        if search_value != "":
            items = webmod.Device.objects.none()
            for myfilter in filters_to_search:
                kwargs = {}
                kwargs[myfilter] = search_value
                items = items.union(webmod.Device.objects.filter(**kwargs))

            #channels = webmod.Channel.objects.filter(name__icontains = search_value)
            #items = items.union(Guest.by_channel(channels))
            #projects = webmod.Project.objects.filter(name__icontains = search_value)
            #items = items.union(Guest.by_project(projects))
        else:
            items = webmod.Device.objects.all()
        return render(request, "device/device-list.html", {'items': items,})
    except Exception as e:
        return JsonResponse({'results':[], 'error':1, 'error-msg':show_exc(e)})

@group_required("admins", "projects")
def device_form(request):
    try:
        if not "obj_id" in request.GET:
            return render(request, 'error_exception.html', {'exc':_('Object not found!')})
        obj = get_or_none(webmod.Device, request.GET["obj_id"]) 
        return render(request, "device/device-form.html", {'obj': obj,})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def device_room(request):
    try:
        if not "obj_id" in request.GET:
            return render(request, 'error_exception.html', {'exc':_('Object not found!')})
        obj = get_or_none(webmod.Device, request.GET["obj_id"]) 
        item_list = Guest.rooms_assigned(obj.project.uuid)
        return render(request, "device/device-room.html", {'obj': obj, 'item_list': item_list})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def device_remove(request):
    obj = get_or_none(webmod.Device, request.GET["obj_id"]) if "obj_id" in request.GET else None
    if obj != None:
        obj.delete()

    items = webmod.Device.objects.all()
    return render(request, "device/device-list.html", {'items':items,})

@group_required("admins","projects")
def device_pagination(request, page=0):
    try:
        items = webmod.Device.objects.all()
        items = items[page*20:(page+1)*20]
        return render(request, "device/device-page.html", {'items':items, 'page':page})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

'''
   Notifications 
'''
def get_notification_guests(value, notification, project):
    guest_ids = notification.guests.all().values_list('guest__id', flat=True)

    filters_to_search = ["name__icontains", "room", "surname__icontains", "email__icontains"]
    now = datetime.datetime.now()
    #now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    values_filter = Q()
    for myfilter in filters_to_search:
        values_filter |= Q(**{myfilter: value})
            
    kwargs = {'check_in__lte': now, 'check_out__gte': now}
    if project != None:
        kwargs["project_id"] = project.uuid

    return Guest.objects.filter(values_filter).filter(**kwargs).exclude(id__in=guest_ids)

def get_notifications(values):
    try:
        project = get_or_none(Project, values.project_id)
        return Notification.objects.filter(project_uuid=project.uuid)
    except:
        return Notification.objects.all()

def get_notifications_project_uuid(values):
    try:
        project = get_or_none(Project, values.project_id)
        return project.uuid
    except:
        return ""

@group_required("admins", "projects")
def notifications(request):
    try:
        items = get_notifications(request)
        context = {'total_items': items.count(), 'items': items[0:ITEMS_PER_PAGE], 'page': 0, 'active': 'notifications'}
        return render (request, "guest/notifications/notifications.html", context)
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def notification_search(request):
    try:
        page = "0"
        search_value = request.GET["s-name"] if "s-name" in request.GET else ""
        items = get_notifications(request)
        if search_value != "":
            filters_to_search = ["guest__name__icontains", "guest__room"]
            values_filter = Q()
            for myfilter in filters_to_search:
                values_filter |= Q(**{myfilter: search_value})
            gu_items = GuestNotification.objects.filter(values_filter).values_list('notification__id', flat=True)
            items = items.filter(id__in = gu_items)
 
        context = {'total_items':  items.count(), 'items': items[int(page)*ITEMS_PER_PAGE:(int(page) + 1)*ITEMS_PER_PAGE], 'page': 0}
        return render(request, "guest/notifications/notification-list.html", context)
    except Exception as e:
        return JsonResponse({'results':[], 'error':1, 'error-msg':show_exc(e)})

@group_required("admins", "projects")
def notification_form(request):
    try:
        project_uuid = get_notifications_project_uuid(request)
        obj = get_or_none(Notification, request.GET["obj_id"]) if "obj_id" in request.GET else Notification.objects.create(project_uuid=project_uuid)
        return render(request, "guest/notifications/notification-form.html", {'obj': obj,})
    except Exception as e:
        return render(request, 'error_exception.html', {'exc':show_exc(e)})

@group_required("admins", "projects")
def notification_remove(request):
    obj = get_or_none(Notification, request.GET["obj_id"]) if "obj_id" in request.GET else None
    if obj != None:
        obj.delete()

    items = get_notifications(request)
    return render(request, "guest/notifications/notification-list.html", {'items':items[0:ITEMS_PER_PAGE]})

@group_required("admins", "projects")
def notification_send(request):
    obj = get_or_none(Notification, request.GET["obj_id"]) if "obj_id" in request.GET else None
    if obj != None:
        obj.public = True
        obj.save()

    items = get_notifications(request)
    return render(request, "guest/notifications/notification-list.html", {'items':items[0:ITEMS_PER_PAGE]})


@group_required("admins", "projects")
def notification_pagination(request):
    try:
        page = get_param(request.GET, "s-page", "0")
        items = get_notifications(request)

        context = {'total_items': items.count(), 'page': page, 'items': items[int(page)*ITEMS_PER_PAGE:(int(page) + 1)*ITEMS_PER_PAGE]}
        return render(request, "guest/notifications/notification-page.html", context)
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def notification_autocomplete(request):
    try:
        value = get_param(request.GET, "value")
        notification_id = get_param(request.GET, "obj_id")
        notification = get_or_none(Notification, notification_id)
        items = []
        if value != "":
            try:
                project = get_or_none(Project, request.project_id)
                items = get_notification_guests(value, notification, project)
            except:
                items = get_notification_guests(value, notification, None)

        return render(request, "guest/notifications/guest-list.html", {'items': items, 'notification': notification.id})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def notification_add_guest(request):
    try:
        guest_id = get_param(request.GET, "obj_id")
        guest = get_or_none(Guest, guest_id)
        notification_id = get_param(request.GET, "notification")
        notification = get_or_none(Notification, notification_id)
        if notification != None and guest != None:
            GuestNotification.objects.create(guest=guest, notification=notification)
        return render(request, "guest/notifications/notification-guests.html", {'obj': notification})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def notification_remove_guest(request):
    try:
        gn_id = get_param(request.GET, "obj_id")
        gn = get_or_none(GuestNotification, gn_id)
        notification = None
        if gn != None:
            notification = gn.notification
            gn.delete()
        return render(request, "guest/notifications/notification-guests.html", {'obj': notification})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})


'''
   Chat
'''
#def get_sender_msg(guest, sender, date=""):
#    return guest.get_messages(False, sender, date)
def get_messages(guest, guest_msg):
    return {'messages': guest.get_messages(guest_msg != "False"), 'guest_msg': guest_msg}

@group_required("admins", "projects")
def show_chat(request):
    guest = _authorized_guest(request, request.GET.get('guest'))
    context = get_messages(guest, request.GET["guest_msg"])
    context["guest"] = guest
    return render(request, "guest/chat.html", context)

@group_required("admins", "projects")
def message_send(request):
    guest = _authorized_guest(request, request.GET.get('guest'))
    guest_msg = request.GET["guest_msg"]
    if guest != None:
        Message.objects.create(guest=guest, guest_msg=(guest_msg != "False"), msg=request.GET["value"])
    return render(request, "guest/messages.html", get_messages(guest, guest_msg))

@group_required("admins", "projects")
def message_remove(request):
    msg = _guest_related_object(request, Message, request.GET.get('obj_id'))
    guest = msg.guest
    guest_msg = "True" if msg.guest_msg else "False"
    msg.delete()
    return render(request, "guest/messages.html", get_messages(guest, guest_msg))

@group_required("admins", "projects", "guests")
def messages_check(request):
    guest = object_or_404(Guest, request.GET.get('guest'))
    guest_msg = request.GET.get('guest_msg', 'True')
    if not authorized_projects(request.user).filter(uuid=guest.project_id).exists():
        if not request.user.groups.filter(name='guests').exists() or not GuestUser.objects.filter(
            guest_uuid=guest.UUID, project_uuid=guest.project_id, username=request.user.username,
        ).exists():
            raise Http404
        guest_msg = 'True'
    return render(request, "guest/messages.html", get_messages(guest, guest_msg))
    #date = datetime.datetime.min
    #if "date" in request.GET and request.GET["date"] != "":
    #    date = datetime.datetime.strptime(request.GET["date"], "%Y-%m-%d %H:%M:%S") + datetime.timedelta(seconds=1)
    #messages = get_sender_msg(guest, request.user, date) if guest_msg == "False" else guest.get_messages(True, None, date)
    #return render(request, "guest/messages.html", {'messages': get_messages(guest_msg), 'guest_msg': request.GET["guest_msg"]})

'''
   Keys
'''
@group_required("admins", "projects")
@require_POST
def key_open(request):
    lock = project_object_or_404(Lock, request.POST.get('obj_id'), authorized_projects(request.user))
    msg = lock.open_lock()
    msg = msg if msg != True else ""
    return HttpResponse(msg)

@group_required("admins", "projects")
def key_change_code(request):
    key = _guest_related_object(request, KeyCode, request.POST.get('key_code'))
    _check_guest_lock_credentials(key.guest)
    try:
        code = request.POST["code"]

        key.guest.change_all_key_code(code)
        return render(request, "guest/keys/guest-keys.html", {"obj": key.guest})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def key_add_card(request):
    guest = _authorized_guest(request, request.GET.get('guest_id'))
    try:
        code = reverse_cardkey(request.GET["value"])
        name = "{} {}".format(guest.name, guest.surname)

        guest.add_all_key_card(code, name)
        return render(request, "guest/keys/guest-keys.html", {"obj": guest})
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def key_remove_card(request):
    key = _guest_related_object(request, KeyCard, request.GET.get('obj_id'))
    _check_guest_lock_credentials(key.guest)
    try:
        guest = key.guest

        key.guest.remove_all_key_cards(key.code)
        return render(request, "guest/keys/guest-keys.html", {"obj": guest})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def key_card_all(request):
    guest = _authorized_guest(request, request.GET.get('obj_id'))
    try:
        return render(request, "guest/keys/guest-keys-all.html", {"obj": guest})
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})


@group_required("admins", "projects")
def key_add_card_all(request):
    guest = _authorized_guest(request, request.GET.get('obj_id'))
    try:
        code = reverse_cardkey(request.GET["value"])
        name = "{} {}".format(guest.name, guest.surname)

        err = guest.add_all_key_card(code, name)
        msg =_("Tarjeta añadida correctamente!") if str(err) == "" or "Error" not in str(err) else "No se ha podido añadir la tarjeta! {}".format(err)
        return render(request, "guest/keys/guest-keys-all-msg.html", {"msg": msg})
        #return HttpResponse(msg);
        #return render(request, "guest/keys/guest-keys-all.html", {"obj": guest, 'msg': True})
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})

'''
    Añadir tarjeta sin login
'''
def key_card_all_ext(request, project_uuid, ext_id):
    try:
        guest = Guest.objects.filter(ext_id=ext_id, project_id=project_uuid).first()
        if guest == None:
            return render(request, "error_exception.html", {'exc': 'Guest not found!'})
        return render(request, "guest/keys/guest-keys-all.html", {"obj": guest})
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})


def key_add_card_all_ext(request, token):
    try:
        guest = get_or_none(Guest, request.GET["obj_id"])
        code = reverse_cardkey(request.GET["value"])
        name = "{} {}".format(guest.name, guest.surname)

        err = guest.add_all_key_card(code, name)
        msg =_("Tarjeta añadida correctamente!") if str(err) == "" or "Error" not in str(err) else "No se ha podido añadir la tarjeta! {}".format(err)
        return render(request, "guest/keys/guest-keys-all-msg.html", {"msg": msg})
        #return HttpResponse(msg);
        #return render(request, "guest/keys/guest-keys-all.html", {"obj": guest, 'msg': True})
    except Exception as e:
        print(e)
        return render(request, "error_exception.html", {'exc':show_exc(e)})

'''
    CARS
'''
@group_required("admins", "projects")
def guest_cars(request):
    guest = _authorized_guest(request, request.GET.get('obj_id'))
    try:
        return render(request, "guest/guest-cars.html", {
            "obj": guest,
            "plate_types": PlateType.objects.available_for_project(guest.project_id),
        })
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_car_add(request):
    guest = _authorized_guest(request, request.GET.get('obj_id'))
    try:
        car = GuestCar.objects.create(guest=guest)
        return render(request, "guest/guest-cars-form.html", {
            "obj": guest,
            "car": car,
            "plate_types": PlateType.objects.available_for_project(guest.project_id),
        })
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_car_remove(request):
    car = _guest_related_object(request, GuestCar, request.GET.get('obj_id'))
    try:
        guest = car.guest
        car.delete()
        return render(request, "guest/guest-cars.html", {"obj": guest})
    except Exception as e:
        return render(request, "error_exception.html", {'exc':show_exc(e)})

@group_required("admins", "projects")
def guest_car_list(request, project_uuid):
    project = get_object_or_404(authorized_projects(request.user), uuid=project_uuid)
    try:
        pcu = get_or_none(ProjectCarUser, project_uuid, "project_uuid")
        guest_list = Guest.objects.filter(project_id=project.uuid)
        car_list = []

        #response = HttpResponse( content_type='text/csv', headers={'Content-Disposition': 'attachment; filename="matriculas.csv"'},)
        _headers = {'Content-Disposition': 'attachment; filename="{}"'.format(pcu.file_name)}
        response = HttpResponse(content_type='text/csv', headers=_headers,)
        writer = csv.writer(response)
        #writer.writerow(['Fecha', 'Pulsera', 'Huésped', 'Zona', 'Entrada/Salida'])
        for item in guest_list:
            if item.have_valid_booking():
                for car in item.cars.all():
                    writer.writerow([car.number, item.check_in, item.check_out])
        return response
    except Exception as e:
        #return HttpResponse("Error: {}".format(e))
        return render(request, "error_exception.html", {'exc':show_exc(e)})
