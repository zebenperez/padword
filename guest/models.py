from django.db import IntegrityError, models, transaction
from django.db.models import Q, Sum
from django.utils.translation import ugettext as _
from django.utils import timezone
from django.utils.text import slugify
from django.urls import reverse
from django.conf import settings
from django.contrib.auth.models import User

from padword.commons import show_exc, new_ui_slug
#from web.models import Channel, Project, Lock, Room
from web.models import Channel, Project, Room
from web.models_lock import Lock, LockRecord
from sensibo.models import SensiboDevice as AdminSensiboDevice

import datetime, pytz, secrets, string, time, unicodedata, uuid


def new_background_job_uuid():
    return str(uuid.uuid4())


def default_guest_check_out():
    return datetime.datetime.now() + datetime.timedelta(days=1)


class Guest(models.Model):
    PID = models.IntegerField(verbose_name='PID', default=0)
    UUID = models.CharField(max_length=255, verbose_name='UUID', default="")
    room = models.CharField(max_length=255, verbose_name='Room', default="")
    name = models.CharField(max_length=255, verbose_name='Name', default="")
    surname = models.CharField(max_length=255, verbose_name='Surname', default="", blank=True, null=True)
    referral = models.CharField(max_length=255, verbose_name='Referral', null=True)
    guest_type = models.CharField(max_length=255, verbose_name='Guest Type', default="guest")
    project_id = models.CharField(max_length=255, verbose_name='Project', default="")
    language = models.CharField(max_length=255, verbose_name='Language', default="")
    birthdate = models.DateField(verbose_name='Birthdate', default=datetime.date.today)
    check_in = models.DateTimeField(verbose_name='Check-In', default=datetime.datetime.now)
    check_out = models.DateTimeField(verbose_name='Check-Out', default=default_guest_check_out)
    language = models.CharField(max_length=255, verbose_name='Language', default="es")
    country = models.CharField(max_length=255, verbose_name='Country', default="es")
    pin = models.CharField(max_length=255, verbose_name='PIN', default="0000000")
    married = models.IntegerField(verbose_name='Married', default=0)
    with_kids = models.IntegerField(verbose_name='With kids', default=0)
    adults = models.IntegerField(verbose_name='Adults', default=0)
    children = models.IntegerField(verbose_name='Childrens', default=0)
    babies = models.IntegerField(verbose_name='Babies', default=0)
    mobile = models.CharField(max_length=255, verbose_name='Mobile', default="", blank=True)
    email = models.CharField(max_length=255, verbose_name='Email', default="", blank=True)
    balance = models.FloatField(verbose_name='Balance', default=0.)
    deleted = models.IntegerField(verbose_name='Deleted', default=0)
    ext_id = models.CharField(max_length=255, verbose_name='External ID', default="", blank=True, null=True)

    @staticmethod
    def _normalized_name(value):
        value = unicodedata.normalize("NFKD", value or "")
        value = "".join(char for char in value if not unicodedata.combining(char))
        return " ".join(value.casefold().split())

    @staticmethod
    def _format_in_house_date(value, project, room=None):
        """Format the server-side lock date in the project's local timezone."""
        raw_value = str(value)
        try:
            server_date = datetime.datetime.strptime(raw_value[:19], "%Y-%m-%d %H:%M:%S")
            server_date = timezone.make_aware(
                server_date, timezone.get_default_timezone()
            )
            return project.local_date(server_date, room).strftime("%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError, OverflowError):
            # Preserve the previous display behavior for malformed legacy values.
            return raw_value[:19]

    @property
    def full_name(self):
        return " ".join(part for part in [self.name, self.surname] if part)

    @property
    def in_house(self):
        lock = Lock.objects.filter(
            room=self.room, project_uuid=self.project_id
        ).order_by("id").first()
        if not lock:
            return ""

        name = self._normalized_name(self.name)
        surname = self._normalized_name(self.surname)
        guest_names = {name, surname, f"{name} {surname}".strip(), f"{surname} {name}".strip()}
        guest_names.discard("")

        lock_records = LockRecord.objects.filter(
            uuid=lock.uuid, success="1"
        ).exclude(lock_date="").order_by("lock_date", "id")
        for lock_record in lock_records:
            if self._normalized_name(lock_record.username) in guest_names:
                return {
                    "name": self.full_name,
                    "date": self._format_in_house_date(
                        lock_record.lock_date, self.project, self.room_obj
                    ),
                }

        return None

    @property
    def project(self):
        try:
            return Project.objects.get(uuid = self.project_id)
        except Exception as e:
            return Project(name='UNKNOWN')

    @property
    def channels(self):
        try:
            channels_uuid = GuestByChannel.objects.filter(UUID = self.UUID).values_list('channel_id', flat=True)
            items = Channel.objects.none()
            for uuid in channels_uuid:
                items = items.union(Channel.objects.filter(uuid=uuid))
            return (items)
        except Exception as e:
            print (show_exc(e))
            return Channel.objects.none()

    @property
    def room_obj(self):
        try:
            return Room.objects.filter(project_uuid=self.project_id, number=self.room).first()
        except Exception as e:
            return Project(name='UNKNOWN')

    @property
    def room_name(self):
        try:
            room = Room.objects.filter(project_uuid=self.project_id, number=self.room).first()
            return f'{room.number} ({room.alias})'
        except Exception as e:
            return ""


    @property
    def check_in_gmt(self):
        return self.project.gmt_date(self.check_in, self.room_obj)

    @property
    def check_out_gmt(self):
        return self.project.gmt_date(self.check_out, self.room_obj)

    @property
    def regime(self):
        try:
            return self.regimes.first().regime
        except:
            return None

    @property
    def guest_type_obj(self):
        return GuestType.objects.filter(uuid=self.guest_type).first()

    @property
    def legacy_pwa_link(self):
        """Original long URL for the legacy PWA (kept for compatibility)."""
        try:
            return "{}{}".format(settings.GUEST_LOCKS_URL, reverse("guest-access-auto", kwargs = {'guest_uuid': self.UUID}))
        except:
            return reverse("guest-access-auto", kwargs = {'guest_uuid': self.UUID})

    @property
    def project_pwa_link(self):
        """Original stable long URL for the project PWA (kept for compatibility)."""
        from project_pwa.models import ProjectPWA

        if not ProjectPWA.objects.filter(
            project_uuid=self.project_id,
            status=ProjectPWA.Status.PUBLISHED,
        ).exists():
            return ""

        url = reverse('project-pwa-project-access-auto', kwargs={
            'project_uuid': self.project_id,
            'guest_uuid': self.UUID,
        })
        try:
            return "{}{}".format(settings.GUEST_LOCKS_URL, url)
        except Exception:
            return url

    @property
    def pwa_link(self):
        """Short link for the legacy PWA, used for newly issued links."""
        return GuestAccessLink.for_guest(self, GuestAccessLink.Target.LEGACY).absolute_url

    @property
    def pwa_link2(self):
        """Short link for the currently published project PWA, if any."""
        from project_pwa.models import ProjectPWA

        if not ProjectPWA.objects.filter(
            project_uuid=self.project_id,
            status=ProjectPWA.Status.PUBLISHED,
        ).exists():
            return ""
        return GuestAccessLink.for_guest(
            self, GuestAccessLink.Target.PROJECT_PWA
        ).absolute_url

    @property
    def card(self):
        return self.cards.first() if self.cards.count() > 0 else GuestCard.objects.create(guest=self)

    @property
    def stripe(self):
        return self.stripes.first() if self.stripes.count() > 0 else GuestStripe.objects.create(guest=self)

    @property
    def lock_code(self):
        key_code = self.keycodes.all().first() 
        return key_code.code if key_code != None else ""

    @property
    def keycodes_status(self):
        """Return the assignment status of the codes for the guest's locks.

        A guest can have more than one applicable lock (room, group and global
        locks).  The list view must therefore not infer the state from an
        arbitrary ``KeyCode`` row.
        """
        locks = list(self.get_locks())
        if not locks:
            return {
                "status": "empty",
                "css_class": "text-danger",
                "tooltip": "",
                # Kept for consumers of the existing REST endpoint.
                "has_empty_code": True,
                "codes": "—",
            }

        codes_by_lock = {}
        for keycode in self.keycodes.filter(lock__in=locks):
            code = str(keycode.code or "").strip()
            if code:
                codes_by_lock.setdefault(keycode.lock_id, []).append(code)

        assigned_locks = [lock for lock in locks if codes_by_lock.get(lock.id)]
        if len(assigned_locks) == len(locks):
            return {
                "status": "complete",
                "css_class": "text-success",
                "tooltip": "{}: {}".format(
                    _("Code"), codes_by_lock[locks[0].id][0]
                ),
                "has_empty_code": False,
                "codes": " · ".join(
                    code for lock in locks for code in codes_by_lock[lock.id]
                ),
            }
        if not assigned_locks:
            return {
                "status": "empty",
                "css_class": "text-danger",
                "tooltip": "",
                "has_empty_code": True,
                "codes": "—",
            }

        return {
            "status": "partial",
            "css_class": "text-orange",
            "tooltip": "",
            "has_empty_code": True,
            "codes": " · ".join(
                code for lock in assigned_locks for code in codes_by_lock[lock.id]
            ),
        }

    @property
    def pax(self):
        if self.adults == 0:
            return 1 + self.children + self.babies
        return self.adults + self.children + self.babies

    @property
    def currency(self):
        try:
            return self.project.currency
        except Exception as e:
            return "€"

    def get_code(self):
        if self.email != None and self.email != "" and "@" in self.email:
            return self.email
        if self.mobile != None and self.mobile != "":
            return self.mobile
        if self.uuid != None and self.uuid != "":
            return self.uuid
        return ""

    def have_valid_booking(self):
        date = pytz.utc.localize(datetime.datetime.now())
        return (self.check_in_gmt <= date and self.check_out_gmt >= date) 
        #date = timezone.now()
        #date = pytz.utc.localize(datetime.datetime.now() + datetime.timedelta(hours=1))
        #return (self.check_in <= date and self.check_out >= date) 
        #date = pytz.utc.localize(datetime.datetime.now())
        #local_date = self.project.local_date(date)
        #return (self.check_in <= local_date and self.check_out >= local_date) 

    #def have_valid_booking2(self):
    #    date = pytz.utc.localize(datetime.datetime.now() + datetime.timedelta(hours=1))
    #    check_in = self.check_in.replace(tzinfo=pytz.utc)
    #    check_out = self.check_out.replace(tzinfo=pytz.utc)
    #    return (check_in <= date and check_out >= date) 

    def check_all_notifications(self):
        guest_notifications = [item.notification.id for item in self.notifications.all()]
        notification_list = Notification.objects.filter(project_uuid=self.project_id, all_users=True).exclude(id__in=guest_notifications)
        for notification in notification_list:
            GuestNotification.objects.create(guest=self, notification=notification)
        return True
        
    def get_not_read_notifications(self):
        limit = datetime.datetime.now() + datetime.timedelta(days=-7)
        return self.notifications.filter(read=False, notification__public=True, notification__date__gte=limit).count()

    def get_public_notifications(self):
        limit = datetime.datetime.now() + datetime.timedelta(days=-7)
        return self.notifications.filter(notification__public=True, notification__date__gte=limit).order_by('-notification__date')

    def get_messages(self, guest_access):
        kwargs = {'guest': self}

        if guest_access: 
            message_list = Message.objects.filter(**kwargs).filter(guest_msg=False).update(guest_read=True)
        else:
            message_list = Message.objects.filter(**kwargs).filter(guest_msg=True).update(sender_read=True)

        return Message.objects.filter(**kwargs)

    def update_regime(self, regime):
        if regime != "":
            reg = Regime.objects.filter(code=regime).first()
            if reg != None:
                self.regimes.all().delete()
                GuestRegime.objects.get_or_create(regime=reg, guest=self)

    '''
        Locks
    '''
    def get_locks(self):
        #return Lock.objects.filter(Q(room=self.room) | Q(room="*")).filter(project_uuid=self.project_id).order_by("-room") if self.room != "" else []
        if self.room == "":
            return []
        items = Lock.objects.none()
        room_list = Lock.objects.filter(room=self.room, project_uuid=self.project_id).order_by("-room")
        global_list = Lock.objects.filter(room="*", group_uuid="", project_uuid=self.project_id).order_by("-room")
        #global_list = Lock.objects.filter(room="*", project_uuid=self.project_id).order_by("-room")
        group_uuid_list = [lock.group_uuid for lock in room_list]
        group_list = Lock.objects.filter(room="*", group_uuid__in=group_uuid_list, project_uuid=self.project_id).order_by("-room")
        if self.room_obj != None:
            room_group_list = Lock.objects.filter(room="*", group_uuid=self.room_obj.lock_group_uuid, project_uuid=self.project_id).order_by("-room")
            return items.union(room_list).union(global_list).union(group_list).union(room_group_list)
        return items.union(room_list).union(global_list).union(group_list)

    def get_locks_json(self):
        #lock_list = Lock.objects.filter(Q(room=self.room) | Q(room="*")).filter(project_uuid=self.project_id).order_by("-room") if self.room != "" else []
        lock_list = self.get_locks()
        lock_list_result = []
        dic = {}
        for lock in lock_list:
            dic["uuid"] = lock.uuid
            dic["alias"] = lock.alias
            dic["codes"] = []
            for code in self.keycodes.filter(lock=lock):
                dic["codes"].append(code.code)
            dic["cards"] = []
            for card in self.keycards.filter(lock=lock):
                dic["cards"].append(card.code)
            lock_list_result.append(dic)
        #return dic
        return lock_list_result

    def get_locks_passcode_json(self):
        lock_list = self.get_locks()
        lock_list_result = []
        dic = {}
        for lock in lock_list:
            dic["uuid"] = lock.uuid
            dic["alias"] = lock.alias
            dic["codes"] = []
            for code in self.keycodes.filter(lock=lock):
                dic["codes"].append(code.code)
            lock_list_result.append(dic)
        return lock_list_result

    def add_key_code(self, lock, code=""):
        #print("-- Add key code {}:{}--".format(lock.alias, code))
        code = self.mobile_to_code() if code == "" else code
        #code_id = lock.set_code(code, self.check_in, self.check_out, "{} {}".format(self.name, self.surname))
        #code_id = lock.set_code(code, self.get_start_date(), self.check_out, "{} {}".format(self.name, self.surname))
        code_id = lock.set_code(code, self.check_in_gmt, self.check_out_gmt, "{} {}".format(self.name, self.surname))
        if not "Error" in str(code_id):
            key = KeyCode.objects.create(lock = lock, guest = self, code = code, code_id = code_id)
        elif "passcode" in str(code_id) and "already exists" in str(code_id):
            for passcode in lock.get_all_passcodes():
                if passcode.get("keyboardPwd") == code:
                    key = KeyCode.objects.create(lock = lock, guest = self, code = code, code_id = passcode.get("keyboardPwdId"))
        else:
            key = KeyCode.objects.create(lock = lock, guest = self)
            return code_id
        return ""

    def add_all_key_code(self, code=""):
        #print("-- Add all key code --")
        err = ""
        for lock in self.get_locks():
            #t2 = datetime.datetime.now()
            error = self.add_key_code(lock, code)
            #t3 = datetime.datetime.now()
            if error != "":
                err = "{}<br/>{}: {}".format(err, lock.alias, error) if err != "" else "{}: {}".format(lock.alias, error)
            #t4 = datetime.datetime.now()
            #print("ADD: {}".format(t3-t2))
            #print("ERR: {}".format(t4-t3))
        return err

    def change_all_key_code(self, code):
        self.remove_all_key_codes()
        time.sleep(2)
        err = self.add_all_key_code(code)
        return err

    def change_all_key_code_date(self):
        err = ""
        for key in self.keycodes.all():
            #start_date = key.guest.check_in - datetime.timedelta(hours=1)
            #errcode = key.lock.change_code(key.code_id, key.code, start_date, key.guest.check_out)
            #errcode = key.lock.change_code(key.code_id, key.code, key.guest.get_start_date(), key.guest.check_out)
            error = key.lock.change_code(key.code_id, key.code, key.guest.check_in_gmt, key.guest.check_out_gmt)
            if error != "":
                err = "{}<br/>{}: {}".format(err, key.lock.alias, error) if err != "" else "{}: {}".format(key.lock.alias, error)
        return err

    def remove_all_key_codes(self):
        for key in self.keycodes.all():
            errcode = key.lock.remove_code(key.code_id, key.code)
            if errcode == 0:
                key.delete()

    def remove_all_key_codes_log(self):
        msg = ""
        for key in self.keycodes.all():
            msg += "<br/> -> Remove code {} from key {}".format(key.code, key.lock.alias)
            errcode = key.lock.remove_code(key.code_id, key.code)
            msg += "<br/> --> {}".format(errcode)
            if errcode == 0:
                key.delete()
        return msg

    def add_all_key_card(self, code, name=""):
        errcode = ""
        for lock in self.get_locks():
            #errcode = lock.add_card(code, self.check_in, self.check_out)
            #errcode = lock.add_card(code, self.get_start_date(), self.check_out)
            errcode = lock.add_card(code, self.check_in_gmt, self.check_out_gmt, name)
            if not "Error" in str(errcode):
                KeyCard.objects.create(code=code, card_id=errcode, lock=lock, guest=self)
        return errcode

    def change_all_key_card_date(self):
        err = ""
        for key in self.keycards.all():
            #start_date = key.guest.check_in - datetime.timedelta(hours=1)
            #errcode = key.lock.change_period_card(key.card_id, start_date, key.guest.check_out)
            #errcode = key.lock.change_period_card(key.card_id, key.guest.get_start_date(), key.guest.check_out)
            error = key.lock.change_period_card(key.card_id, key.guest.check_in_gmt, key.guest.check_out_gmt)
            if error != "":
                err = "{}<br/>{}: {}".format(err, key.lock.alias, error) if err != "" else "{}: {}".format(key.lock.alias, error)
        return err

    def remove_all_key_cards(self, code=""):
        key_list = self.keycards.filter(code=code) if code != "" else self.keycards.all()
        for key in key_list:
            errcode = key.lock.remove_card(key.card_id, key.code)
            if errcode == 0:
                key.delete()

    def remove_all_key_cards_log(self, code=""):
        key_list = self.keycards.filter(code=code) if code != "" else self.keycards.all()
        msg = ""
        for key in key_list:
            msg += "<br/> -> Remove card code {} from key {}".format(key.code, key.lock.alias)
            errcode = key.lock.remove_card(key.card_id, key.code)
            msg += "<br/> --> {}".format(errcode)
            if errcode == 0:
                key.delete()
        return msg

    def change_room(self, new_room=""):
        #t1 = datetime.datetime.now()
        current_code = self.keycodes.first()
        card_list = list(self.keycards.all().values_list('code', flat=True).distinct())
        self.remove_all_key_codes()
        self.remove_all_key_cards()
        self.room = new_room
        self.save()
        #t2 = datetime.datetime.now()
        err = ""
        if current_code != None:
            err += self.add_all_key_code(current_code.code)
        else:
            err += self.add_all_key_code()
        #t3 = datetime.datetime.now()

        for code in card_list:
            self.add_all_key_card(code)
        #t4 = datetime.datetime.now()
        #print("START: {}".format(t1))
        #print("REMOVE: {}".format(t2-t1))
        #print("CODES: {}".format(t3-t2))
        #print("CARDS: {}".format(t4-t3))
        #print("TOTAL: {}".format(t4-t1))
        return err

    def can_open_lock(self, lock):
        return bool(lock and self.project_id and lock.project_uuid == self.project_id
                    and (self.room == lock.room or lock.room == '*'))

    def mobile_to_code(self):
        try:
            return self.mobile.rstrip()[-4:]
        except:
            return ""

    '''
        Sensibo
    '''
    def remove_all_sensibo_devices(self):
        for dev in self.sensibo_devices.all():
            dev.delete()

    def change_sensibo_devices(self, new_room):
        self.remove_all_sensibo_devices()
        dev_list = AdminSensiboDevice.objects.filter(room=new_room)
        for dev in dev_list:
            SensiboDevice.objects.create(guest=self, uuid=dev.uuid, name=dev.name)

#    '''
#        Access Zones
#    '''
#    def access_zones(self):
#        return WristbandAccessZone.objects.filter(project_uuid=self.project_id)

    '''
        Cars
    '''
    @property
    def plates(self):
        return ",".join([item.number for item in self.cars.all()])

    def add_plate(self, plate, plate_type=None):
        GuestCar.objects.get_or_create(
            number=plate, guest=self, defaults={"plate_type": plate_type}
        )

    def add_plates(self, plates, plate_type=None):
        for number in plates.split(","):
            GuestCar.objects.get_or_create(
                number=number, guest=self, defaults={"plate_type": plate_type}
            )

    def sync_cloudbeds_plates(self, plate="", plate2=""):
        """Replace this Cloudbeds subreservation's plates with its latest data."""
        plates = []
        for number in (plate, plate2):
            number = (number or "").strip()
            if number and number not in plates:
                plates.append(number)

        # A booking update is authoritative: do not preserve a previous
        # Cloudbeds value and then merge the new one into it.
        self.cars.all().delete()
        for number in plates:
            GuestCar.objects.create(number=number, guest=self)

    def manage_plates(self, plates):
        current_plates = GuestCar.objects.all().delete()
        for number in plates.split(","):
            GuestCar.objects.create(number=number, guest=self)

    '''
        Access points
    '''
    def cards_for_access(self):
        c_list = []
        card_list = self.keycards.all()
        band_list = [item.code for item in self.bands.all()]
        for c in card_list:
            code_list = [item.code for item in c_list]
            if c.code not in code_list and c.code not in band_list:
                c_list.append(c)
        return c_list

    '''
        Statics
    '''
    @classmethod
    def by_project(cls, projects):
        try:
            items = Guest.objects.none()
            if isinstance(projects, models.query.QuerySet):
                for project_uuid in projects.all().values_list('uuid', flat=True):
                    items = items.union(Guest.objects.filter(project_id = project_uuid))
            else:
                items = Guest.objects.filter(project_id = projects.uuid)
            return items
        except Exception as e:
            print (show_exc(e))
            return Guest.objects.none()

    @classmethod
    def by_channel(cls, channels):
        try:
            items = GuestByChannel.objects.none()
            if isinstance(channels, models.query.QuerySet):
                for channel_uuid in channels.all().values_list('uuid', flat=True):
                    items = items.union(GuestByChannel.objects.filter(channel_id = channel_uuid))
            else:
                items = GuestByChannel.objects.filter(channel_id = channels.uuid)
            items = Guest.objects.filter(UUID__in = items.all().values_list('UUID', flat=True))
            return items
        except Exception as e:
            print (show_exc(e))
            return Guest.objects.none()
       
    @staticmethod
    def current_by_room_project(room, project):
        date = datetime.datetime.now()
        return Guest.objects.filter(room=room, project_id=project, check_in__lte=date, check_out__gte=date)

    @staticmethod
    def check_valid_booking(project, code, room=""):
        #date = datetime.datetime.now()
        date = datetime.datetime.now() + datetime.timedelta(hours=1)
        if room != "":
            return Guest.objects.filter(Q(mobile=code) | Q(email=code)).filter(project_id=project, room=room, check_in__lte=date, check_out__gte=date).first()
        return Guest.objects.filter(Q(mobile=code) | Q(email=code)).filter(project_id=project, check_in__lte=date, check_out__gte=date).first()

    @staticmethod
    def rooms_assigned(project):
        date = datetime.datetime.now()
        return Guest.objects.filter(project_id=project, check_in__lte=date, check_out__gte=date)
               
    def delete_all(self):
        self.remove_all_key_codes()
        self.remove_all_key_cards()
        self.remove_all_sensibo_devices()
        self.delete()

    def delete_soft(self):
        msg = self.remove_all_key_codes_log()
        msg += self.remove_all_key_cards_log()
        self.remove_all_sensibo_devices()
        self.deleted = 1
        self.save()
        return msg

    class Meta:
        if len (settings.DATABASES) > 1:
            managed = False
            db_table = 'guests'
        ordering = ('project_id', '-check_in', '-check_out')
        verbose_name = _('Guest')


class GuestAccessLink(models.Model):
    """Revocable, non-guessable short link to one of a guest's PWAs."""

    CODE_LENGTH = 12
    CODE_ALPHABET = string.ascii_letters + string.digits

    class Target(models.TextChoices):
        LEGACY = 'legacy', _('Legacy PWA')
        PROJECT_PWA = 'project_pwa', _('Project PWA')

    guest = models.ForeignKey(
        Guest, on_delete=models.CASCADE, related_name='access_links'
    )
    target = models.CharField(max_length=20, choices=Target.choices)
    code = models.CharField(max_length=CODE_LENGTH, unique=True, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def for_guest(cls, guest, target):
        """Return the stable short link for a guest and a PWA type.

        The database constraint makes this idempotent even when two workers
        generate an invitation at the same time.  A random code collision is
        retried, rather than being assumed impossible.
        """
        try:
            return cls.objects.get(guest=guest, target=target)
        except cls.DoesNotExist:
            pass

        for _ in range(10):
            code = ''.join(secrets.choice(cls.CODE_ALPHABET) for _ in range(cls.CODE_LENGTH))
            try:
                with transaction.atomic():
                    return cls.objects.create(
                        guest=guest,
                        target=target,
                        code=code,
                        expires_at=guest.check_out_gmt,
                    )
            except IntegrityError:
                # It may be the (guest, target) race or the extremely unlikely
                # random code collision.  In either case, prefer the saved row.
                link = cls.objects.filter(guest=guest, target=target).first()
                if link:
                    return link
        raise RuntimeError('Could not create a unique guest access link')

    @property
    def is_active(self):
        return self.revoked_at is None and self.expires_at >= timezone.now()

    @property
    def absolute_url(self):
        project = Project.objects.filter(uuid=self.guest.project_id).only('name').first()
        project_slug = slugify(project.name) if project else ''
        # A project may be removed after a link has been generated.  Keep a
        # valid, non-sensitive fallback in that exceptional case.
        project_slug = project_slug or 'proyecto'
        url = reverse(
            'guest-access-short-project',
            kwargs={'project_slug': project_slug, 'code': self.code},
        )
        return '{}{}'.format(getattr(settings, 'GUEST_LOCKS_URL', ''), url)

    def __str__(self):
        return '{} ({})'.format(self.code, self.target)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['guest', 'target'], name='guest_access_link_per_target'
            ),
        ]
        ordering = ['-created_at']
        verbose_name = _('Guest access link')
        verbose_name_plural = _('Guest access links')

class GuestReferral(models.Model):
    name = models.CharField(max_length=255, verbose_name=_('Name'), default="", unique=True, null=False, blank=False)
    code = models.IntegerField(verbose_name=_('Code'), unique=True)
    created_at = models.DateTimeField(verbose_name=_('Created at'), default=datetime.datetime.now)
    updated_at = models.DateTimeField(verbose_name=_('Updated at'), default=datetime.datetime.now)

    class Meta:
        if len (settings.DATABASES) > 1:
            managed = False
            db_table = 'guest_referrals'
        ordering = ('name', 'created_at', 'updated_at')
        verbose_name = _('Guest')

class GuestByChannel(models.Model):
#     channel = models.ForeignKey('web.Channel', to_field='uuid', on_delete=models.SET_NULL, null=True)
#     project = models.ForeignKey('web.Project', to_field='uuid', on_delete=models.SET_NULL, null=True)
    PID = models.IntegerField(verbose_name='PID')
    UUID = models.CharField(max_length=255, verbose_name='UUID')
    room = models.CharField(max_length=255, verbose_name='Room')
    name = models.CharField(max_length=255, verbose_name='Name')
    surname = models.CharField(max_length=255, verbose_name='Surname')
    project_id = models.CharField(max_length=255, verbose_name='Project')
    channel_id = models.CharField(max_length=255, verbose_name='Channel')
    language = models.CharField(max_length=255, verbose_name='Language')
    check_in = models.DateTimeField(verbose_name='Check-In')
    check_out = models.DateTimeField(verbose_name='Check-Out')
    referral = models.CharField(max_length=255, verbose_name='Referral', default="")
    guest_type = models.CharField(max_length=255, verbose_name='Guest Type', default="guest")
    birthdate = models.DateField(verbose_name='Birthdate', default=datetime.date.today)
    country = models.CharField(max_length=255, verbose_name='Country', default="es")
    pin = models.CharField(max_length=255, verbose_name='PIN', default="0000000")
    married = models.IntegerField(verbose_name='Married', default=0)
    with_kids = models.IntegerField(verbose_name='With kids', default=0)
    adults = models.IntegerField(verbose_name='Adults', default=0)
    children = models.IntegerField(verbose_name='Childrens', default=0)
    babies = models.IntegerField(verbose_name='Babies', default=0)
    mobile = models.CharField(max_length=255, verbose_name='Mobile', default="")
    email = models.CharField(max_length=255, verbose_name='Email', default="")
    balance = models.FloatField(verbose_name='Balance', default=0.)
    deleted = models.IntegerField(verbose_name='Deleted', default=0)

    @property
    def project(self):
        try:
            return Project.objects.get(uuid = self.project_id)
        except Exception as e:
            return Project(name='UNKNOWN')

    @property
    def channel(self):
        try:
            return Channel.objects.get(uuid = self.channel_id)
        except Exception as e:
            return Channel(name='UNKNOWN')

    @classmethod
    def by_project(cls, projects):
        try:
            items = Guest.objects.none()
            if isinstance(projects, models.query.QuerySet):
                for project_uuid in projects.all().values_list('uuid', flat=True):
                    items = items.union(Guest.objects.filter(project_id = project_uuid))
            else:
                items = Guest.objects.filter(project_id = projects.uuid)
            return items
        except Exception as e:
            print (show_exc(e))
            return Guest.objects.none()

    @classmethod
    def by_channel(cls, channels):
        try:
            items = Guest.objects.none()
            if isinstance(channels, models.query.QuerySet):
                for channel_uuid in channels.all().values_list('uuid', flat=True):
                    items = items.union(Guest.objects.filter(channel_id = channel_uuid))
            else:
                items = Guest.objects.filter(channel_id = channels.uuid)
            return items
        except Exception as e:
            print (show_exc(e))
            return Guest.objects.none()
        

    class Meta:
        if len (settings.DATABASES) > 1:
            managed = False
            db_table = 'guests-by-channel'
        verbose_name = _('Guest')


class Notification(models.Model):
    all_users = models.BooleanField(verbose_name=_("All users"), default=False)
    public = models.BooleanField(verbose_name=_("Public"), default=False)
    date = models.DateTimeField(verbose_name='Date', default=datetime.datetime.now)
    subject = models.CharField(max_length=600, verbose_name=_('Subject'), default="")
    msg = models.TextField(verbose_name=_("Message"), default="", blank=True)
    project_uuid = models.CharField(max_length=255, verbose_name='Project', default="")

    @property
    def project(self):
        try:
            return Project.objects.get(uuid = self.project_uuid)
        except Exception as e:
            return Project(name='UNKNOWN')

    class Meta:
        verbose_name = _('Notification')
        ordering = ('-date',)

class GuestNotification(models.Model):
    read = models.BooleanField(verbose_name=_("Read"), default = False)
    guest = models.ForeignKey(Guest, on_delete=models.CASCADE, verbose_name=_("Guest"), related_name="notifications")
    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, verbose_name=_("Notification"), related_name="guests", null=True)

    class Meta:
        verbose_name = _('Guest notification')

class Message(models.Model):
    guest_read = models.BooleanField(verbose_name=_('Guest Readed'), default=False)
    sender_read = models.BooleanField(verbose_name=_('Sender Readed'), default=False)
    guest_msg = models.BooleanField(verbose_name=_('Guest Message'), default=False)
    date = models.DateTimeField('date', auto_now_add=True)
    msg = models.TextField(verbose_name=_("Message"), default="", blank=True)
    guest = models.ForeignKey(Guest, verbose_name=_("Guest"), on_delete=models.CASCADE, blank=True, null=True, related_name="messages")
    #sender = models.ForeignKey(User, verbose_name=_("Sender"), on_delete=models.CASCADE, blank=True, null=True, related_name="messages_sent")

    class Meta:
        verbose_name = _("Chat")
        verbose_name_plural = _("Chat")
        ordering = ["date"]

class KeyCode(models.Model):
    code = models.CharField(max_length=100, verbose_name=_('Code'), default="")
    code_id = models.CharField(max_length=100, verbose_name=_('Code Id'), default="")
    lock = models.ForeignKey(Lock, verbose_name=_("Lock"), on_delete=models.CASCADE, blank=True, null=True, related_name="keycodes")
    guest = models.ForeignKey(Guest, verbose_name=_("Guest"), on_delete=models.CASCADE, blank=True, null=True, related_name="keycodes")

    class Meta:
        verbose_name = _("Key")
        verbose_name_plural = _("Keys")

class KeyCard(models.Model):
    code = models.CharField(max_length=100, verbose_name=_('Code'), default="")
    card_id = models.CharField(max_length=100, verbose_name=_('Card Id'), default="")
    lock = models.ForeignKey(Lock, verbose_name=_("Lock"), on_delete=models.CASCADE, blank=True, null=True, related_name="keycards")
    guest = models.ForeignKey(Guest, verbose_name=_("Guest"), on_delete=models.CASCADE, blank=True, null=True, related_name="keycards")

    class Meta:
        verbose_name = _("Key")
        verbose_name_plural = _("Keys")

class SensiboDevice(models.Model):
    uuid = models.CharField(max_length=200, verbose_name=_('UUID'), default="")
    name = models.CharField(max_length=255, verbose_name=_('Name'), default="")
    start_time = models.CharField(max_length=20, verbose_name=_('Start Time'), default="")
    mode = models.CharField(max_length=20, verbose_name=_('Mode'), default="")
    temp = models.CharField(max_length=20, verbose_name=_('Temp'), default="")
    level = models.CharField(max_length=20, verbose_name=_('Level'), default="")
    guest = models.ForeignKey(Guest, verbose_name=_("Guest"), on_delete=models.CASCADE, blank=True, null=True, related_name="sensibo_devices")

    class Meta:
        verbose_name = _("Sensibo device")
        verbose_name_plural = _("Sensibo devices")


#class WristbandType(models.Model):
#    code = models.CharField(max_length=50, verbose_name=_("Code"), default="", blank=True)
#    name = models.CharField(max_length=255, verbose_name=_("Name"), default="", blank=True)
#
#    class Meta:
#        verbose_name = _("Wristband type")
#        verbose_name_plural = _("Wristbands type")
#
#class Wristband(models.Model):
#    kid = models.BooleanField(verbose_name=_("Kid"), default=False)
#    locks = models.BooleanField(verbose_name=_("Locks"), default=False)
#    code = models.CharField(max_length=255, verbose_name=_('Code'), default="")
#    name = models.CharField(max_length=255, verbose_name=_('Name'), default="")
#    guest = models.ForeignKey(Guest, verbose_name=_("Guest"), on_delete=models.CASCADE, blank=True, null=True, related_name="bands")
#    type = models.ForeignKey(WristbandType, verbose_name=_("Type"), on_delete=models.SET_NULL, blank=True, null=True)
#
#    @property
#    def balance(self):
#        try:
#            return self.balances.aggregate(Sum('amount'))["amount__sum"] if self.balances.count() > 0 else 0
#        except Exception as e:
#            print(e)
#            return -1
#
#    def can_access_zone(self, zone):
#        if self.guest == None:
#            return False
#        zones = [item.zone for item in self.guest.zones.all()]
#        return (zone in zones)
#
#    @staticmethod
#    def get_active_by_project(project, code):
#        #now = datetime.datetime.now()
#        #now = timezone.now()
#        now = project.local_date(timezone.now())
#        now = now.strftime("%Y-%m-%d %H:%M:%S")
#        return Wristband.objects.filter(code=code, guest__project_id=project.uuid, guest__deleted=False, guest__check_in__lte=now, guest__check_out__gte=now).first()
#
#    class Meta:
#        verbose_name = _("Wristband")
#        verbose_name_plural = _("Wristbands")
#
#class WristbandBalance(models.Model):
#    date = models.DateTimeField(verbose_name=_('Date'), default=datetime.datetime.now)
#    amount = models.FloatField(verbose_name=_('Amount'), default=0)
#    desc = models.TextField(verbose_name=_("Description"), default="", blank=True)
#    wristband = models.ForeignKey(Wristband, verbose_name=_("Wristband"), on_delete=models.CASCADE, blank=True, null=True, related_name="balances")
#
#    class Meta:
#        verbose_name = _("Wristband balance")
#        verbose_name_plural = _("Wristbands balance")
#
#class WristbandLog(models.Model):
#    date = models.DateTimeField(verbose_name=_('Date'), default=datetime.datetime.now)
#    desc = models.TextField(verbose_name=_("Description"), default="", blank=True)
#    wristband = models.ForeignKey(Wristband, verbose_name=_("Wristband"), on_delete=models.CASCADE, blank=True, null=True, related_name="logs")
#
#    class Meta:
#        verbose_name = _("Wristband log")
#        verbose_name_plural = _("Wristbands log")
#
#class WristbandAccessZone(models.Model):
#    reset_time = models.TimeField(_("Reset Time"), blank=True, default=datetime.time(23, 00))
#    uuid = models.CharField(max_length = 255, verbose_name= _('UUID'), default=new_ui_slug)
#    name = models.CharField(max_length=255, verbose_name='Name', default="")
#    project_uuid = models.CharField(max_length = 255, verbose_name= _('Project UUID'), default='')
#
#    @property
#    def project(self):
#        try:
#            return Project.objects.get(uuid = self.project_uuid)
#        except Exception as e:
#            return Project(name='UNKNOWN')
#
#
#    class Meta:
#        verbose_name = _("Wristband Access Zone")
#        verbose_name_plural = _("Wristbands Access Zones")
#        ordering = ["-id"]
#
#class WristbandAccessZoneTimes(models.Model):
#    ini_time = models.TimeField(_("Initial Time"), blank=True, default=datetime.time(8, 00))
#    end_time = models.TimeField(_("End Time"), blank=True, default=datetime.time(20, 00))
#    zone = models.ForeignKey(WristbandAccessZone,verbose_name=_("Zone"),on_delete=models.CASCADE,blank=True,null=True,related_name="timetable")
#
#    class Meta:
#        verbose_name = _("Wristband Access Point")
#        verbose_name_plural = _("Wristbands Access Points")
#
#class WristbandAccessPoint(models.Model):
#    in_point = models.BooleanField(verbose_name=_("In point"), default=False)
#    close = models.BooleanField(verbose_name=_("Close"), default=False)
#    uuid = models.CharField(max_length = 255, verbose_name= _('UUID'), default=new_ui_slug)
#    name = models.CharField(max_length=255, verbose_name='Name', default="")
#    zone = models.ForeignKey(WristbandAccessZone,verbose_name=_("Zone"),on_delete=models.CASCADE,blank=True,null=True,related_name="accesspoints")
#
#    def is_open(self):
#        now = datetime.datetime.now()
#        for item in self.zone.timetable.all():
#            i_time = now.replace(hour=item.ini_time.hour, minute=item.ini_time.minute)
#            e_time = now.replace(hour=item.end_time.hour, minute=item.end_time.minute)
#            if now > i_time and now < e_time:
#                return True
#        return False
#
#    class Meta:
#        verbose_name = _("Wristband Access Point")
#        verbose_name_plural = _("Wristbands Access Points")
#
#class WristbandAccessZoneGuest(models.Model):
#    guest = models.ForeignKey(Guest, on_delete=models.CASCADE, verbose_name=_("Guest"), related_name="zones")
#    zone = models.ForeignKey(WristbandAccessZone, verbose_name=_("Zone"), on_delete=models.CASCADE, blank=True, null=True, related_name="guests")
#
#    class Meta:
#        verbose_name = _("Wristband Access Zone Guest")
#        verbose_name_plural = _("Wristbands Access Zone Guest")
#
#class WristbandAccess(models.Model):
#    inside = models.BooleanField(verbose_name=_("Inside"), default=False)
#    date = models.DateTimeField(verbose_name=_('Date'), default=datetime.datetime.now)
#    wristband = models.ForeignKey(Wristband, verbose_name=_("Wristband"), on_delete=models.CASCADE, blank=True, null=True, related_name="access")
#    access_point = models.ForeignKey(WristbandAccessPoint,verbose_name=_("Access Point"),on_delete=models.SET_NULL,blank=True,null=True,related_name="accesspoints")
#
#    class Meta:
#        verbose_name = _("Wristband access")
#        verbose_name_plural = _("Wristbands access")
#        ordering = ["-date"]
#
#class WristbandBackup(models.Model):
#    kid = models.BooleanField(verbose_name=_("Kid"), default=False)
#    locks = models.BooleanField(verbose_name=_("Locks"), default=False)
#    code = models.CharField(max_length=255, verbose_name=_('Code'), default="")
#    name = models.CharField(max_length=255, verbose_name=_('Name'), default="")
#    guest_uuid = models.CharField(max_length=255, verbose_name=_('Guest UUID'), default="")
#    guest_name = models.CharField(max_length=255, verbose_name=_('Guest name'), default="")
#    guest_mobile = models.CharField(max_length=255, verbose_name=_('Guest mobile'), default="")
#    guest_email = models.CharField(max_length=255, verbose_name=_('Guest email'), default="")
#    guest_room = models.CharField(max_length=255, verbose_name=_('Guest room'), default="")
#    check_in = models.DateTimeField(verbose_name='Check-In', default=datetime.datetime.now)
#    check_out = models.DateTimeField(verbose_name='Check-Out', default=datetime.datetime.now)
#    type = models.CharField(max_length=255, verbose_name=_('Name'), default="")
#
#    @property
#    def balance(self):
#        try:
#            return self.balances.aggregate(Sum('amount'))["amount__sum"] if self.balances.count() > 0 else 0
#        except Exception as e:
#            print(e)
#            return -1
#
#    class Meta:
#        verbose_name = _("Wristband backup")
#        verbose_name_plural = _("Wristbands backups")
#
#class WristbandBackupBalance(models.Model):
#    date = models.DateTimeField(verbose_name=_('Date'), default=datetime.datetime.now)
#    amount = models.FloatField(verbose_name=_('Amount'), default=0)
#    desc = models.TextField(verbose_name=_("Description"), default="", blank=True)
#    wristband = models.ForeignKey(WristbandBackup, verbose_name=_("Wristband"), on_delete=models.CASCADE, blank=True, null=True, related_name="balances")
#
#    class Meta:
#        verbose_name = _("Wristband backup balance")
#        verbose_name_plural = _("Wristbands backup balance")
#

'''
    Regime
'''
class Regime(models.Model):
    totem_pay = models.BooleanField(verbose_name=_("Pago en totem"), default=False)
    code = models.CharField(max_length=50, verbose_name='Code', default="")
    alt_code = models.CharField(max_length=50, verbose_name='Code', default="")
    name = models.CharField(max_length=255, verbose_name='Name', default="")
    project_uuid = models.CharField(max_length = 255, verbose_name= _('Project UUID'), default='')

    @property
    def project(self):
        try:
            return Project.objects.get(uuid = self.project_uuid)
        except Exception as e:
            return None

    class Meta:
        verbose_name = _('Regime')

class ProjectRegime(models.Model):
    regime = models.ForeignKey(Regime, on_delete=models.CASCADE, verbose_name=_("Regime"), related_name="projects")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, verbose_name=_("Project"), related_name="regimes")

class GuestRegime(models.Model):
    regime = models.ForeignKey(Regime, on_delete=models.CASCADE, verbose_name=_("Regime"), related_name="guests")
    guest = models.ForeignKey(Guest, on_delete=models.CASCADE, verbose_name=_("Guest"), related_name="regimes")

'''
    Guest Type
'''
class GuestType(models.Model):
    uuid = models.CharField(max_length = 255, verbose_name= _('UUID'), default=new_ui_slug)
    code = models.CharField(max_length=10, verbose_name='Code', default="")
    name = models.CharField(max_length=255, verbose_name='Name', default="")
    discount = models.FloatField(verbose_name='Descuento', default=0.)
    project_uuid = models.CharField(max_length = 255, verbose_name= _('Project UUID'), default='')

    class Meta:
        verbose_name = _('Tipo de huésped')

'''
    Guest Card
'''
class GuestCard(models.Model):
    number = models.CharField(max_length=255, verbose_name='Name', default="")
    date = models.CharField(max_length=10, verbose_name='Date', default="")
    code = models.CharField(max_length=10, verbose_name='Code', default="")
    guest = models.ForeignKey(Guest, on_delete=models.CASCADE, verbose_name=_("Guest"), related_name="cards")

    class Meta:
        verbose_name = _('Card guest')

class GuestStripe(models.Model):
    stripe_id = models.CharField(max_length=100, verbose_name='Stripe Id', default="")
    payment_method = models.CharField(max_length=100, verbose_name='Stripe Payment Method', default="")
    guest = models.ForeignKey(Guest, on_delete=models.CASCADE, verbose_name=_("Guest"), related_name="stripes")

    class Meta:
        verbose_name = _('Card guest')

class GuestLockLog(models.Model):
    date = models.DateTimeField(verbose_name=_('Date'), default=datetime.datetime.now, null=True)
    lock_uuid = models.CharField(max_length = 255, verbose_name= _('lock UUID'), default='')
    guest_uuid = models.CharField(max_length = 255, verbose_name= _('Project UUID'), default='')

    @property
    def lock(self):
        try:
            return Lock.objects.get(uuid=self.lock_uuid)
        except:
            return None

    @property
    def guest(self):
        try:
            return Guest.objects.get(UUID=self.guest_uuid)
        except:
            return None

    @staticmethod
    def get_guest_name(lock_uuid, date):
        ini_date = date.replace(second=0)
        end_date = date.replace(second=59)
        gll = GuestLockLog.objects.filter(lock_uuid=lock_uuid, date__range=[ini_date, end_date]).first()
        if gll != None:
            guest = gll.guest
            if guest != None:
                return guest.name 
        return ""

'''
    Guest Car
'''
class GuestCar(models.Model):
    number = models.CharField(max_length=50, verbose_name='Number', default="")
    guest = models.ForeignKey(Guest, on_delete=models.CASCADE, verbose_name=_("Guest"), related_name="cars")
    plate_type = models.ForeignKey(
        "vehicle_access.PlateType",
        on_delete=models.SET_NULL,
        verbose_name=_("Tipo de matrícula"),
        related_name="guest_cars",
        null=True,
        blank=True,
    )

    @property
    def guest_name(self):
        return "{} {}".format(self.guest.name, self.guest.surname) if self.guest != None else ""

    @property
    def date_in(self):
        return self.guest.check_in if self.guest != None else ""

    @property
    def date_out(self):
        return self.guest.check_out if self.guest != None else ""

    class Meta:
        verbose_name = _('Guest Car')


class BackgroundJob(models.Model):
    allow_generic_edits = False

    TYPE_CLOSE_BANDS = 'close_bands'
    TYPE_GENERAL_OPENING = 'general_opening'
    TYPE_LOCK_TASKS = 'lock_tasks'

    STATUS_PENDING = 'pending'
    STATUS_RUNNING = 'running'
    STATUS_SUCCESS = 'success'
    STATUS_ERROR = 'error'

    JOB_TYPES = (
        (TYPE_CLOSE_BANDS, 'Close bands'),
        (TYPE_GENERAL_OPENING, 'General opening'),
        (TYPE_LOCK_TASKS, 'Lock tasks'),
    )

    STATUSES = (
        (STATUS_PENDING, 'Pending'),
        (STATUS_RUNNING, 'Running'),
        (STATUS_SUCCESS, 'Success'),
        (STATUS_ERROR, 'Error'),
    )

    uuid = models.CharField(max_length=36, verbose_name='UUID', default=new_background_job_uuid, unique=True, db_index=True)
    job_type = models.CharField(max_length=50, verbose_name='Job type', choices=JOB_TYPES)
    status = models.CharField(max_length=20, verbose_name='Status', choices=STATUSES, default=STATUS_PENDING, db_index=True)
    project_uuid = models.CharField(max_length=255, verbose_name='Project UUID', default='', db_index=True)
    request_id = models.UUIDField(null=True, blank=True, editable=False)
    username = models.CharField(max_length=255, verbose_name='Username', default='', blank=True)
    params = models.JSONField(verbose_name='Params', default=dict, blank=True)
    result = models.JSONField(verbose_name='Result', default=dict, blank=True)
    error_message = models.TextField(verbose_name='Error message', default='', blank=True)
    attempts = models.PositiveIntegerField(verbose_name='Attempts', default=0)
    started_at = models.DateTimeField(verbose_name='Started at', null=True, blank=True)
    finished_at = models.DateTimeField(verbose_name='Finished at', null=True, blank=True)
    created_at = models.DateTimeField(verbose_name='Created at', auto_now_add=True)
    updated_at = models.DateTimeField(verbose_name='Updated at', auto_now=True)
    webhook_body = models.TextField(default='', blank=True, editable=False)
    webhook_attempts = models.PositiveIntegerField(default=0, editable=False)
    webhook_next_attempt_at = models.DateTimeField(null=True, blank=True, db_index=True, editable=False)
    webhook_delivered_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = _('Background job')
        verbose_name_plural = _('Background jobs')
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['project_uuid', 'request_id'], name='job_project_request_unique'),
        ]

    def __str__(self):
        return '{} {} {}'.format(self.id, self.job_type, self.status)
