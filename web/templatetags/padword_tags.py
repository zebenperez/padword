from django.utils.safestring import mark_safe
from django import template
from django.db import DatabaseError
from django.urls import reverse
from django.utils import translation 
from django.utils.translation import ugettext_lazy as _ 

from padword.commons import show_exc, get_items_per_page, user_in_group, get_or_none
from web.models import IntegrationProjectLink, Project, ProjectUser, ProjectLockUser
from web.models_lock import Lock
from web.project_manager_views import workspace_route_name
from contents.models import Allergen, Category, CategoryUser, Feature, ItemPromo, PaymentType

from datetime import datetime
import logging
import ast
import string, random, json, os

register = template.Library()
logger = logging.getLogger(__name__)


@register.inclusion_tag('web/components/project-integration-provision.html')
def project_integration_provision(project, return_route='', confirm_provision=False):
    try:
        link = IntegrationProjectLink.objects.filter(project_id=project.pk).values(
            'status', 'last_synced_at'
        ).first()
    except DatabaseError:
        logger.exception('Could not read Integrations provisioning status for project %s', project.pk)
        link = {'status': 'unavailable'}

    return {
        'project': project,
        'link': link,
        'return_route': return_route,
        'confirm_provision': confirm_provision,
    }


@register.simple_tag(takes_context=True)
def project_workspace_url(context, route, *args):
    """Resolve a project-workspace route in the current workspace namespace."""
    return reverse(workspace_route_name(context.get('request'), route), args=args)


@register.simple_tag(takes_context=True)
def project_workspace_route_name(context, route):
    """Return a route name for components that expect a named URL."""
    return workspace_route_name(context.get('request'), route)

'''
    Filters
'''
@register.filter
def in_group(user, group):
    try:
        return user.groups.filter(name=group).exists()
    except:
        return False

@register.filter
def currency(json_str):
    try:
        json_dict = json.loads(json_str)
        return "{:.2f} {}".format(float(json_dict["value"]), json_dict["type"])
    except Exception as e:
        return "UNSETTING"

@register.filter
def add_float(a, b):
    try:
        return a + b
    except Exception as e:
        return 0

@register.filter
def mult(a, b):
    try:
        return a * b
    except Exception as e:
        return 0

@register.filter
def random_str(nchars='128'):
    try:
        n = int(nchars)
    except:
        n = 128
    return (''.join(random.choice(string.ascii_letters) for i in range(n)))

#@register.filter()
#def have_allergen(obj, allergen):
#    a_list = [item.allergen for item in obj.allergen_list.all()]
#    return allergen in a_list

#@register.filter()
#def have_feature(obj, feature):
#    a_list = [item.feature for item in obj.features.all()]
#    return feature in a_list

#@register.filter()
#def have_payment_type(obj, payment_type):
#    a_list = [item.payment_type for item in obj.payment_types.all()]
#    return payment_type in a_list

@register.filter()
def is_empty(json_str, lang):
    try:
        lang = lang.split('-')[0]
        json_dict = json.loads(json_str)
        return (json_dict[lang.upper()] == "")
    except:
        try:
            json_dict = json.loads(json_str)
            return (json_dict[list(json_dict.keys())[0]] == "")
        except Exception as e:
            try:
                json_dict = json.loads(json_str)
                keys = json_dict.keys()
                return (json_dict[keys[0]] == "")
            except Exception as e:
                return (json_str == "")

@register.filter()
def can_add_cat(user):
    if user_in_group(user, "admins") or user_in_group(user, "projects"):
        return True
    return False 

@register.filter()
def can_edit_cat(user):
    if user_in_group(user, "admins") or user_in_group(user, "projects"):
        return True

    if user_in_group(user, "categories"):
        cu = CategoryUser.objects.filter(username=user.username).first()
        if cu != None and cu.view_cat:
            return True
    return False 

@register.filter()
def can_remove_cat(user):
    if user_in_group(user, "admins") or user_in_group(user, "projects"):
        return True

    if user_in_group(user, "categories"):
        cu = CategoryUser.objects.filter(username=user.username).first()
        if cu != None and cu.remove_cat:
            return True
    return False 

@register.filter
def str_to_date(value):
    return datetime.fromtimestamp(value/1000.0).strftime("%Y-%m-%d %H:%M:%S")

@register.filter
def str_to_local_date(value, project):
    return project.local_date(datetime.fromtimestamp(value/1000.0)).strftime("%Y-%m-%d %H:%M:%S")

@register.filter
def str_to_local_date_room(value, lock):
    room = lock.room_obj
    if lock.room == "*":
        room_lock = Lock.objects.filter(project_uuid=lock.project_uuid, group_uuid=lock.group_uuid).exclude(room="*").exclude(room="").first()
        if room_lock != None:
            room = room_lock.room_obj
    if room != None:
        return lock.project.local_date(datetime.fromtimestamp(value/1000.0), room).strftime("%Y-%m-%d %H:%M:%S")
    else:
        return lock.project.local_date(datetime.fromtimestamp(value/1000.0)).strftime("%Y-%m-%d %H:%M:%S")

@register.filter
def have_menu(user_project, menu):
    up = user_project.split("|")
    pu = ProjectUser.objects.filter(username=up[0], project_uuid=up[1]).first()
    if pu == None:
        return False
    # NEW
    for m in pu.menus_mod.all().order_by('order'):
        if m.menu != None and m.menu.code == menu:
            return True
    # DEPRECATED
    for m in pu.menus.split(";"):
        if m == menu:
            return True
    return False
    #return menu in pu.menus

@register.filter
def have_menu_promo(user_project, menu):
    up = user_project.split("|")
    pu = ProjectUser.objects.filter(username=up[0], project_uuid=up[1]).first()
    if pu == None:
        return False
    for m in pu.menus_promo.split(";"):
        if m == menu:
            return True
    return False
 
@register.filter
def have_key(url, key):
    return key in url

@register.filter
def get_share_text(lock, code):
    plu = get_or_none(ProjectLockUser, lock.project.uuid, "project_uuid")
    return plu.text_to_share.replace("__CODE__", code)

@register.filter
def replace(string, val):
    return string.replace("{}", val)

@register.filter
def get_obj(uuid, model):
    try:
        obj = eval("{}.objects.get(uuid='{}')".format(model,uuid))
        return obj
    except Exception as e:
        return None

@register.filter
def addstr(arg1,arg2):
    return(mark_safe(str(arg1)+str(arg2)))

@register.filter
def items_in_bookings(fi,item):
    try:
        return fi.items_in_bookings(item).count()
    except Exception as e:
        return (0)

@register.filter
def project_expiration(user):
    obj = ProjectUser.objects.filter(username=user.username).first()
    if obj != None and obj.project != None:
        return obj.project.expiration.strftime("%d del %m del %Y")
    else:
        return ""

@register.filter
def get_locks_number(project):
    return Lock.objects.filter(project_uuid=project.uuid).count()

@register.filter
def get_assigned_locks_number(project):
    room_num = Lock.objects.filter(project_uuid=project.uuid).exclude(room="").count()
    box_num = Lock.objects.filter(project_uuid=project.uuid, box=True, room="").count()
    def_num = Lock.objects.filter(project_uuid=project.uuid, default=True, room="").count()
    return room_num + box_num + def_num

'''
    Simple Tags
'''
@register.simple_tag
def get_logo():
    try:
        from padword.settings import LOGO
        return LOGO
    except:
        return ""

@register.simple_tag(takes_context=True)
def current(context, url, **kwargs):
    try:
        request = context['request']
        if request.get_full_path().startswith(reverse(url)) :
            return "active current"
        else:
            return ""
    except:
        return ""

@register.simple_tag(takes_context=True)
def current_exact(context, url, **kwargs):
    try:
        request = context['request']
        reverseurl = reverse(url, kwargs=eval(str(kwargs)))
        if reverseurl == request.get_full_path() :
            return "active current"
        else:
            return ""
    except:
        return ""

@register.simple_tag(takes_context=True)
def current_lang(context):
    try:
        request = context['request']
        lang = request.GET['lang'] if 'lang' in request.GET else request.LANGUAGE_CODE
        return lang.upper()
    except:
        return "ES"

@register.simple_tag
def idx_page (idx, page, items_per_page):
    try:
        return (int(idx) + int(page)*int(items_per_page))
    except:
        return 0

@register.simple_tag(takes_context=True)
def padword_translate(context, json_str):
    try:
        request = context['request']
        #try:
        #    lang = request.GET['lang'] if 'lang' in request.GET else context['guest'].language
        #except:
        #    lang = request.GET['lang'] if 'lang' in request.GET else request.LANGUAGE_CODE
        if "lang" in request.GET:
            lang = request.GET["lang"]
        else:
            lang = context["guest"].language if "guest" in context else translation.get_language()
        lang = lang.split('-')[0]
        json_dict = json.loads(json_str)
        return mark_safe(json_dict[lang.upper()])
    except:
        try:
            json_dict = json.loads(json_str)
            return mark_safe(json_dict[list(json_dict.keys())[0]])
        except Exception as e:
            try:
                json_dict = json.loads(json_str)
                keys = json_dict.keys()
                return mark_safe(json_dict[keys[0]])
            except Exception as e:
                return mark_safe(json_str)

@register.simple_tag()
def padword_translate_menu(json_str, lang):
    try:
        json_dict = json.loads(json_str)
        # Algunos nombres históricos se guardaron como JSON serializado dos
        # veces. Decodificamos el segundo nivel si fuera necesario.
        if isinstance(json_dict, str):
            json_dict = json.loads(json_dict)
    except (TypeError, ValueError):
        try:
            # Admite el formato de diccionario que suele pegarse desde Python:
            # {'ES': 'Matrículas'}.
            json_dict = ast.literal_eval(json_str)
        except (TypeError, ValueError, SyntaxError):
            return json_str

    try:
        if not isinstance(json_dict, dict):
            return json_str

        language_code = str(lang or "").split("-")[0].upper()
        value = json_dict.get(language_code)
        if value is None:
            value = json_dict.get("ES")
        if value is None and json_dict:
            value = next(iter(json_dict.values()))
        return mark_safe(value or "")
    except (AttributeError, TypeError, ValueError):
        return json_str

#@register.simple_tag(takes_context=True)
#def padword_translate_short(context, json_str, chars):
#    val = ""
#    try:
#        request = context['request']
#        try:
#            lang = request.GET['lang'] if 'lang' in request.GET else context['guest'].language
#        except:
#            lang = request.GET['lang'] if 'lang' in request.GET else request.LANGUAGE_CODE
#        lang = lang.split('-')[0]
#        json_dict = json.loads(json_str)
#        val = json_dict[lang.upper()]
#    except:
#        try:
#            json_dict = json.loads(json_str)
#            val = json_dict[list(json_dict.keys())[0]]
#        except Exception as e:
#            try:
#                json_dict = json.loads(json_str)
#                keys = json_dict.keys()
#                val = json_dict[keys[0]]
#            except Exception as e:
#                val = json_str
#    return mark_safe("{}...".format(val[:chars])) if len(val) > chars else mark_safe(val)

@register.simple_tag(takes_context=True)
def padword_translate_obj(context, obj_id):
    try:
        #request = context['request']
        #try:
        #    lang = request.GET['lang'] if 'lang' in request.GET else context['guest'].language
        #except:
        #    lang = request.GET['lang'] if 'lang' in request.GET else request.LANGUAGE_CODE
        obj = get_obj(obj_id, 'Category')
        if obj != None:
            lang = context["guest"].language if "guest" in context else translation.get_language()
            lang = lang.split('-')[0]
            json_str = obj.name
            json_dict = json.loads(json_str)
            return mark_safe(json_dict[lang.upper()])
        else:
            return "UNKNOWN"
    except Exception as e:
        print (show_exc(e))
        try:
            json_dict = json.loads(json_str)
            return json_dict[list(json_dict.keys())[0]]
        except Exception as e:
            try:
                json_dict = json.loads(json_str)
                keys = json_dict.keys()
                return json_dict[keys[0]]
            except Exception as e:
                return json_str

@register.simple_tag(takes_context=True)
def is_current_lang(context, language, true_alternative='current', false_alternative=''):
    try:
        request = context['request']
        lang = request.GET['lang'] if 'lang' in request.GET else request.LANGUAGE_CODE
        lang = lang.split('-')[0]
        if (lang.upper() == language.upper()):
            return (true_alternative)
        return (false_alternative)
    except Exception as e:
        return true_alternative

@register.simple_tag
def get_user_img(user):
    try:
        if user.groups.filter(name="projects").exists():
            obj = ProjectUser.objects.filter(username=user.username).first()
            if obj != None: 
                return obj.image.url
    except:
        pass
    return ""

@register.simple_tag
def items_per_page():
    return get_items_per_page()

@register.simple_tag
def get_category_url(cat_uuid):
    cat = Category.objects.filter(uuid=cat_uuid).first()
    if cat != None:
        return cat.url
    return ""


'''
    Inclusion Tags
'''
@register.inclusion_tag('link-css.html')
def get_css_project(pk_proj):
    try:
        from padword.settings import STATIC_URL, STATIC_ROOT
        path = f'{STATIC_ROOT}/css/menu_prj_{pk_proj}.css'
        url = f'{STATIC_URL}css/menu_prj_{pk_proj}.css'
        print(path)
        if os.path.exists(path):
            return {'url':url}
        return {'url':None}
    except Exception as e:
        print (show_exc(e))
    return {'url':None}

@register.inclusion_tag('project-menu.html', takes_context=True)
def get_project_menu(context, user, active=""):
    try:
        pu_list = ProjectUser.objects.filter(username=user.username)
        return {'user': user, 'pu_list': pu_list, "active": active, "project": context["request"].session["project"]}
    except:
        return {}

@register.inclusion_tag('main-menu.html', takes_context=True)
def get_main_menu(context, user, path="", active=""):
    try:
        if user.groups.filter(name="guests").exists():
            return {'user': user, 'menu': "guests", "active": active}
        if user.groups.filter(name="categories").exists():
            obj = CategoryUser.objects.filter(username=user.username).first()
            if obj != None: 
                return {'user': user, 'menu': "categories", 'view_cat': obj.view_cat, "active": active}
                #return {'user': user, 'menu': "categories", "category": obj.category}
        if user.groups.filter(name="projects").exists():
            # A project user can have a distinct menu configuration for each
            # project.  The header stores the selected project in the session,
            # so use that ProjectUser instead of arbitrarily taking the first
            # record for the user.
            request = context.get('request')
            selected_project_uuid = request.session.get('project', '') if request else ''
            obj = ProjectUser.objects.filter(
                username=user.username,
                project_uuid=selected_project_uuid,
            ).first() if selected_project_uuid else None
            if obj is None:
                # Keep the existing behaviour until a project has been
                # selected (for example, immediately after an old session).
                obj = ProjectUser.objects.filter(username=user.username).first()
            if obj != None: 
                lang = translation.get_language()
                return {'user':user,'menu':"projects","project":obj.project,"project_user":obj,"path":path,"active":active,"lang":lang}
        if user.groups.filter(name="project_admin").exists():
            return {'user': user, 'menu': "project_admin", "active": active}
        if user.groups.filter(name="project_subadmin").exists():
            return {'user': user, 'menu': "project_subadmin", "active": active}
        if user.groups.filter(name="project_satadmin").exists():
            return {'user': user, 'menu': "project_satadmin", "active": active}
        if user.groups.filter(name="project_manager").exists():
            return {'user': user, 'menu': "project_manager", "active": active}
        if user.groups.filter(name="project_integrations").exists():
            return {'user': user, 'menu': "project_integrations", "active": active}
        if user.groups.filter(name="project_manager_admin").exists():
            return {'user': user, 'menu': "project_manager_admin", "active": active}
        if user.groups.filter(name="admins").exists() or user.is_superuser:
            return {'user': user, 'menu': "admins", "active": active}
    except:
        return {}

@register.inclusion_tag('web/second-menu.html')
def get_second_menu(user):
    try:
        if user.groups.filter(name="guests").exists():
            return {'user': user, 'menu': "guests"}
        if user.groups.filter(name="projects").exists():
            obj = ProjectUser.objects.filter(username=user.username).first()
            if obj != None: 
                return {'user': user, 'menu': "projects", "project": obj.project}
        if user.groups.filter(name="admins").exists() or user.is_superuser:
            return {'user': user, 'menu': "admins"}
    except Exception as e:
        return {}

@register.inclusion_tag('ark.html')
def ark(url, div, **kwargs):
    go = False
    try:
        kwargs = eval(str(kwargs))
        go = kwargs.pop('go', False)
        prefix = kwargs.pop('prefix', False)
        posfix = kwargs.pop('posfix', False)
        url = reverse(url, kwargs=kwargs)
        return {'div':div, 'url':url}#, 'go':go, 'prefix':prefix, 'posfix':posfix}
    except Exception as e:
        url = reverse(url)
        return {'div':div, 'url':url, 'go':go}

#@register.inclusion_tag('contents/prices.html')
#def show_prices(obj):
#    return {'obj': obj,}
#
#@register.inclusion_tag('contents/allergens.html')
#def show_allergen(obj):
#    return {'obj': obj, 'item_list': Allergen.objects.all()}
#
#@register.inclusion_tag('contents/extras.html')
#def show_extras(obj):
#    return {'obj': obj,}
#
@register.inclusion_tag('contents/features.html')
def show_feature(obj):
    return {'obj': obj, 'item_list': Feature.objects.all()}

@register.inclusion_tag('contents/payment-types.html')
def show_payment_types(obj):
    return {'obj': obj, 'item_list': PaymentType.objects.all()}

#@register.inclusion_tag('contents/promos.html')
#def show_promos(obj):
#    return {'obj': obj,}
#
@register.inclusion_tag('bookings/show-promo-gallery.html')
def get_promos(obj):
    promo_list = ItemPromo.get_current(obj.project_uuid)
    return {'category': obj, 'promo_list': promo_list, 'total_images': len(promo_list)+obj.images.all().count()}

#@register.inclusion_tag('contents/emails.html')
@register.inclusion_tag('forms/emails.html')
def show_emails(obj):
    return {'obj': obj, 'email_texts': obj.get_email_texts}

@register.inclusion_tag('forms/timetable.html')
def show_timetable(obj):
    return {'obj': obj,}

#@register.inclusion_tag('project_user_menu.html')
@register.inclusion_tag('project-menu.html')
def show_timetable(project_user):
    return {'project_user': project_user,}
