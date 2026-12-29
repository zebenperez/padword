from django.apps import apps
from django.db.models import Max
from django.contrib.auth.models import User
from django.http import Http404
from PIL import Image
from datetime import datetime
from padword.project_access import GLOBAL_ADMIN_GROUPS, authorized_projects, object_or_404, user_groups
from .models import AnswerInstance, Form, FormInstance, FormInstanceInfo, FormInstanceLog, GuestUser

import qrcode, io
import logging
logger = logging.getLogger(__name__)


'''
    Guests functions
'''
def get_guest(username, project_uuid):
    #gu = GuestUser.objects.filter(project_uuid=project_uuid, username=username).first()
    #return gu.guest if gu != None else None
    gu_list = GuestUser.objects.filter(project_uuid=project_uuid, username=username)
    for gu in gu_list:
        if gu.guest != None:
            return gu.guest
    return None


def get_guest_total_items(username, project_uuid):
    guest = get_guest(username, project_uuid)
    return FormInstance.get_all_items(guest).count() if guest != None else 0


def authorized_booking(request, booking_id):
    booking = object_or_404(FormInstance, booking_id)
    user = request.user
    groups = user_groups(user)
    if user.is_superuser or groups & GLOBAL_ADMIN_GROUPS:
        return booking

    form = booking.form
    category = form.get_category if form else None
    if category is None:
        raise Http404
    if 'projects' in groups and authorized_projects(user).filter(uuid=category.project_uuid).exists():
        return booking
    category_user = getattr(request, 'category_user', None)
    if 'categories' in groups and category_user and category_user.categories.filter(pk=category.pk).exists():
        return booking
    if 'guests' in groups and booking.guest_uuid and GuestUser.objects.filter(
        username=user.username, project_uuid=category.project_uuid, guest_uuid=booking.guest_uuid,
    ).exists():
        return booking
    raise Http404

def get_login_template(cat_uuid):
    if cat_uuid != "":
        form = Form.objects.filter(category=cat_uuid).first()
        if form.form_type.template_login != "":
            return form.form_type.template_login
    return 'guest_form_login.html'

'''
    Form functions
'''
def get_or_create_form_instance(form, guest_uuid, guest_name=""):
    if form.form_type.order:
        fi, created = FormInstance.objects.get_or_create(form_uuid=form.uuid, guest_uuid=guest_uuid, guest_name=guest_name, status_list__isnull=True)
        #fi, created = FormInstance.objects.get_or_create(form_uuid=form.uuid, guest_uuid=guest_uuid)
        return fi
    return None

def get_or_create_form_instance_tpv(form, pos_uuid, table_uuid, guest_name=""):
    if form.form_type.order:
        fi, created = FormInstance.objects.get_or_create(form_uuid=form.uuid, pos_uuid=pos_uuid, table_uuid=table_uuid, status_list__isnull=True)
        if created:
            fi.date = form.project.local_date(datetime.now())
            if guest_name != "":
                fi.guest_name = guest_name
            fi.save()
        #fi, created = FormInstance.objects.get_or_create(form_uuid=form.uuid, guest_uuid=guest_uuid)
        return fi
    return None

def get_or_create_form_instance_info_tpv(fi, pos, table):
    if fi.form.form_type.order:
        fi_list = FormInstanceInfo.objects.filter(fi=fi)
        if len(fi_list) > 1:
            fi_list.delete()
        fi_info, created = FormInstanceInfo.objects.get_or_create(fi=fi)
        fi_info.pos=pos
        fi_info.table=table
        fi_info.save()
        return fi_info
    return None

def get_or_create_form_instance_info_client_tpv(fi, client, band, band_name=""):
    if fi.form.form_type.order:
        fi_list = FormInstanceInfo.objects.filter(fi=fi)
        if len(fi_list) > 1:
            fi_list.delete()
        fi_info, created = FormInstanceInfo.objects.get_or_create(fi=fi)
        fi_info.client = "{} {}".format(client.name, client.surname)
        fi_info.client_id = client.id
        fi_info.client_mobile = client.mobile
        fi_info.client_email = client.email
        fi_info.client_room = client.room
        fi_info.client_regime = client.regime.code if client.regime != None else ""
        fi_info.band = band
        fi_info.band_name = band_name
        fi_info.save() 
        return fi_info
    return None

def get_or_create_answer_instance(fi, q, f, index):
    ai, created = AnswerInstance.objects.get_or_create(form_instance=fi, question=q, field=f, index=index)
    return ai

def get_answer_instance(fi, q, f, index):
    return AnswerInstance.objects.filter(form_instance=fi, question=q, field=f, index=index).first()

def get_max_index(q, fi):
    max_index = AnswerInstance.objects.filter(form_instance = fi, question = q).aggregate(Max('index'))['index__max']
    return 0 if max_index == None else max_index

def clone_form_instance(fi, vacancy):
    fi_id = fi.id
    new_fi = fi
    new_fi.pk = None
    new_fi.save()
    ai_list = AnswerInstance.objects.filter(form_instance__id = fi_id)
    for ai in ai_list:
        new_ai = ai
        new_ai.pk = None
        new_ai.form_instance = new_fi
        new_ai.save()

def generate_qr(data, logo, color, color_back):
    #qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=10, border=4)
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_H)
    qr.add_data(data)
    qr.make(fit=True)

    if logo != None and logo != "":
        img = qr.make_image(fill_color=color, back_color=color_back).convert('RGB')

        basewidth = 150
        img_logo = Image.open(logo)
        wpercent = (basewidth / float(img_logo.size[0]))
        hsize = int((float(img_logo.size[1]) * float(wpercent)))
        img_logo = img_logo.resize((basewidth, hsize), Image.ANTIALIAS)

        pos = ((img.size[0] - img_logo.size[0]) // 2, (img.size[1] - img_logo.size[1]) // 2)
        img.paste(img_logo, pos)
    else:
        img = qr.make_image(fill_color=color, back_color=color_back)

    byteIO = io.BytesIO()
    img.save(byteIO, format='PNG')
    byteArr = byteIO.getvalue()

    return byteArr

def check_timetable(form):
    timetables = form.timetables.all()
    if len(timetables) == 0:
        return True
    now = datetime.now()
    for tt in timetables:
        if tt.check_day(now.weekday()) and tt.check_time((now.hour * 60) + now.minute):
            return True
        #if (not tt.check_day(now.weekday())) or (tt.check_day(now.weekday()) and not tt.check_time((now.hour * 60) + now.minute)):
        #    return tt.desc
    return False

'''
    Common Functions
'''
def user_in_group(user, group_name):
    return bool(user.groups.filter(name=group_name))

def get_max_value(value, max_value):
    return get_float(value) if get_float(value) < get_float(max_value) else get_float(max_value)

def write_log(user, fi, text):
    FormInstanceLog.objects.create(user=user, form_instance=fi, text=text)

