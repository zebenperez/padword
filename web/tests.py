import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib import messages
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, User
from django.contrib.sessions.models import Session
from django.db import IntegrityError
from django.http import HttpResponse
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import FormInstance
from guest.models import Guest, KeyCode, Notification
from padword.commons import create_obj_str, get_or_none_str
from padword.cron_jobs import read_cron_jobs, update_cron

from .models import Company, Menu, Project, ProjectLockUser, ProjectUser
from .models_lock import Lock
from .ttlock import TTlockAPIError


class GatewayTokenErrorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.project = Project.objects.create(
            name='Gateway project', uuid='gateway-project', created_at=now, expiration=now,
        )
        cls.admin = User.objects.create_user(username='gateway-admin')
        cls.admin.groups.add(Group.objects.create(name='admins'))
        cls.project_user = User.objects.create_user(username='gateway-user')
        cls.project_user.groups.add(Group.objects.create(name='projects'))
        ProjectUser.objects.create(username=cls.project_user.username, project_uuid=cls.project.uuid)

    def test_expired_token_links_admin_to_lock_settings(self):
        self.client.force_login(self.admin)
        url = reverse('gateways-by-project', args=[self.project.pk])
        error = TTlockAPIError(10004, 'invalid grant')
        with patch.object(Project, 'gateway_list', side_effect=error):
            response = self.client.get(url)

        settings_url = reverse('project-details', args=[self.project.pk, 'locks'])
        self.assertTemplateUsed(response, 'web/gateways/token-error.html')
        self.assertContains(response, f'href="{settings_url}"', status_code=502)
        self.assertNotContains(response, 'invalid grant', status_code=502)

    def test_revoked_token_tells_project_user_to_contact_admin(self):
        self.client.force_login(self.project_user)
        url = reverse('gateways-by-project2')
        error = TTlockAPIError(10004, 'invalid grant')
        with patch.object(Project, 'gateway_list', return_value=[{'gatewayId': 11}]):
            with patch.object(Project, 'gateway_lock_list', side_effect=error):
                response = self.client.get(url)

        settings_url = reverse('project-details', args=[self.project.pk, 'locks'])
        self.assertContains(response, 'Pide a un administrador de Padword', status_code=502)
        self.assertNotContains(response, f'href="{settings_url}"', status_code=502)


class ProjectLockUserTokenTests(SimpleTestCase):
    def test_new_token_expiration_starts_at_issuance(self):
        now = timezone.now()
        user = ProjectLockUser(last_refresh=now - timedelta(days=100))
        token = {'access_token': 'access', 'refresh_token': 'refresh', 'uid': '1', 'expires_in': 7776000}

        with patch('web.models.ShLock.get_token', return_value=token):
            with patch('web.models.timezone.now', return_value=now), patch.object(user, 'save') as save:
                user.get_token()

        save.assert_called_once_with()
        self.assertEqual(user.created, now)
        self.assertEqual(user.expire_date, now + timedelta(seconds=token['expires_in']))

    def test_failed_issuance_preserves_existing_token(self):
        user = ProjectLockUser(token='existing')
        error = TTlockAPIError(10007, 'invalid account')
        with patch('web.models.ShLock.get_token', return_value=error), patch.object(user, 'save') as save:
            with self.assertRaises(TTlockAPIError) as raised:
                user.get_token()

        self.assertIs(raised.exception, error)
        self.assertEqual(user.token, 'existing')
        save.assert_not_called()


class AutosaveAuthModelTests(SimpleTestCase):
    routes = (
        ('get', '/web/autosave_field/'),
        ('get', '/web/autosave_fields/'),
        ('get', '/contents/autosave_field/'),
        ('post', '/contents/autosave_field_post/'),
        ('get', '/pwa/autosave_field/'),
    )

    def test_generic_autosave_routes_require_login(self):
        for method, path in self.routes:
            with self.subTest(path=path):
                send = getattr(self.client, method)
                response = send(path, {'model_name': 'user_remote.PWUser'})
                self.assertEqual(response.status_code, 401)

    @patch('django.contrib.auth.middleware.get_user', return_value=User(username='editor'))
    def test_generic_autosave_routes_reject_auth_and_session_models(self, _get_user):
        models = (
            'auth.User', 'auth.Group', 'auth.Permission', 'sessions.Session', 'sessions.session',
            'admin.LogEntry', 'authtoken.Token', 'contenttypes.ContentType', 'token_blacklist.OutstandingToken',
            'user_remote.PWUser', 'USER_REMOTE.pwuser',
        )
        for method, path in self.routes:
            send = getattr(self.client, method)
            for model_name in models:
                with self.subTest(path=path, model_name=model_name):
                    response = send(path, {'model_name': model_name})
                    self.assertEqual(response.status_code, 403)


class AutoremoveTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.project = Project.objects.create(uuid='delete-test-project', created_at=now, expiration=now)
        other = Project.objects.create(uuid='other-delete-test-project', created_at=now, expiration=now)
        cls.notification = Notification.objects.create(project_uuid=cls.project.uuid, date=now)
        cls.other_notification = Notification.objects.create(project_uuid=other.uuid, date=now)
        cls.project_user = User.objects.create_user(username='delete-project-user')
        cls.project_user.groups.add(Group.objects.create(name='projects'))
        ProjectUser.objects.create(project_uuid=cls.project.uuid, username=cls.project_user.username)
        cls.admin = User.objects.create_user(username='delete-admin')
        cls.admin.groups.add(Group.objects.create(name='admins'))

    def setUp(self):
        self.url = reverse('autoremove_obj')
        self.data = {'model_name': 'guest.notification', 'obj_id': self.notification.pk}

    def test_public_autoremove_routes_are_retired(self):
        self.assertEqual(self.url, '/web/autoremove_obj/')
        for prefix in ('contents', 'pwa'):
            path = f'/{prefix}/autoremove_obj/'
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path, self.data).status_code, 404)
                self.assertIn(self.client.post(path, self.data).status_code, (404, 405))
        self.assertTrue(Notification.objects.filter(pk=self.notification.pk).exists())

    def test_anonymous_post_and_authenticated_get_cannot_delete(self):
        self.assertEqual(self.client.post(self.url, self.data).status_code, 401)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url, self.data).status_code, 405)
        self.assertTrue(Notification.objects.filter(pk=self.notification.pk).exists())

    @override_settings(CSRF_FAILURE_VIEW='django.views.csrf.csrf_failure')
    def test_admin_post_requires_csrf_and_deletes_with_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(self.url, self.data).status_code, 403)
        self.assertTrue(Notification.objects.filter(pk=self.notification.pk).exists())
        client.get(reverse('auth_login'))
        token = client.cookies['csrftoken'].value
        self.assertEqual(client.post(self.url, {**self.data, 'csrfmiddlewaretoken': token}).status_code, 204)
        self.assertFalse(Notification.objects.filter(pk=self.notification.pk).exists())

    def test_project_user_can_only_delete_notifications_for_their_project(self):
        self.client.force_login(self.project_user)
        self.assertEqual(self.client.post(self.url, {**self.data, 'obj_id': self.other_notification.pk}).status_code, 404)
        self.assertTrue(Notification.objects.filter(pk=self.other_notification.pk).exists())
        self.assertEqual(self.client.post(self.url, self.data).status_code, 204)
        self.assertFalse(Notification.objects.filter(pk=self.notification.pk).exists())

    def test_admin_cannot_delete_models_outside_the_allowlist(self):
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {'model_name': 'auth.user', 'obj_id': self.project_user.pk})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(User.objects.filter(pk=self.project_user.pk).exists())

    def test_project_user_cannot_delete_a_booking(self):
        now = timezone.now()
        booking = FormInstance.objects.create(date=now, send_date=now)
        self.client.force_login(self.project_user)
        response = self.client.post(self.url, {'model_name': 'bookings.forminstance', 'obj_id': booking.pk})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(FormInstance.objects.filter(pk=booking.pk).exists())

    def test_supervisor_cannot_delete_projects_or_companies(self):
        supervisor = User.objects.create_user(username='delete-supervisor')
        supervisor.groups.add(Group.objects.create(name='project_manager_admin'))
        self.client.force_login(supervisor)
        company = Company.objects.create(name='Delete test company', created_at=timezone.now())
        for obj in (self.project, company):
            with self.subTest(model=obj._meta.label_lower):
                data = {'model_name': obj._meta.label_lower, 'obj_id': obj.pk}
                self.assertEqual(self.client.post(self.url, data).status_code, 403)
                self.assertTrue(type(obj).objects.filter(pk=obj.pk).exists())


class ProjectObjectAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.member = User.objects.create_user(username='scope-member')
        cls.member.groups.add(Group.objects.create(name='projects'))
        cls.manager = User.objects.create_user(username='scope-manager')
        cls.manager.groups.add(Group.objects.create(name='project_manager'))
        cls.project = Project.objects.create(uuid='scope-project', manager=cls.manager, created_at=now, expiration=now)
        cls.other = Project.objects.create(uuid='scope-other-project', created_at=now, expiration=now)
        cls.membership = ProjectUser.objects.create(project_uuid=cls.project.uuid, username=cls.member.username)
        cls.guest = Guest.objects.create(UUID='scope-guest', project_id=cls.project.uuid, room='10', check_in=now, check_out=now)
        cls.other_guest = Guest.objects.create(UUID='scope-other-guest', project_id=cls.other.uuid, room='10', check_in=now, check_out=now)
        cls.lock = Lock.objects.create(uuid='scope-lock', project_uuid=cls.project.uuid, room='10', last_update=now)
        cls.other_lock = Lock.objects.create(uuid='scope-other-lock', project_uuid=cls.other.uuid, room='10', last_update=now)

    def setUp(self):
        self.client.force_login(self.member)

    @patch('guest.views.render', return_value=HttpResponse())
    def test_guest_form_and_details_use_active_project(self, render):
        details = reverse('guest-details-by-project', args=[self.other_guest.pk])
        form = reverse('guest-form-by-project')
        self.assertEqual(self.client.get(details).status_code, 404)
        self.assertEqual(self.client.get(form, {'obj_id': self.other_guest.pk}).status_code, 404)
        render.assert_not_called()
        self.assertEqual(self.client.get(reverse('guest-details-by-project', args=[self.guest.pk])).status_code, 200)
        self.assertEqual(render.call_args.args[2]['obj'], self.guest)

    @patch('guest.models.Guest.change_all_key_code')
    @patch('guest.models.Guest.delete_soft')
    def test_foreign_guest_cannot_be_removed_or_changed(self, delete_soft, change_code):
        self.assertEqual(self.client.get(reverse('guest-soft-remove-by-project', args=[self.other_guest.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('guest-update-code'), {'obj_id': self.other_guest.pk}).status_code, 404)
        delete_soft.assert_not_called()
        change_code.assert_not_called()

    @patch('guest.models.Guest.change_all_key_code')
    def test_guest_credentials_cannot_change_a_lock_in_another_project(self, change_code):
        KeyCode.objects.create(guest=self.guest, lock=self.other_lock)
        response = self.client.get(reverse('guest-update-code'), {'obj_id': self.guest.pk})
        self.assertEqual(response.status_code, 404)
        change_code.assert_not_called()

    @patch('web.models_lock.Lock.open_lock', autospec=True, return_value=True)
    def test_opening_requires_post_and_an_authorized_project(self, open_lock):
        for route in ('locks-open', 'guest-key-open'):
            with self.subTest(route=route):
                url = reverse(route)
                self.assertEqual(self.client.get(url, {'obj_id': self.lock.pk}).status_code, 405)
                self.assertEqual(self.client.post(url, {'obj_id': self.other_lock.pk, 'project_uuid': self.project.uuid}).status_code, 404)
        open_lock.assert_not_called()
        self.assertEqual(self.client.post(reverse('locks-open'), {'obj_id': self.lock.pk}).status_code, 200)
        open_lock.assert_called_once_with(self.lock)

    @patch('web.models_lock.Lock.open_lock', autospec=True, return_value=True)
    def test_lock_manager_can_operate_only_managed_projects(self, open_lock):
        self.client.force_login(self.manager)
        url = reverse('locks-open')
        self.assertEqual(self.client.post(url, {'obj_id': self.other_lock.pk}).status_code, 404)
        self.assertEqual(self.client.post(url, {'obj_id': self.lock.pk}).status_code, 200)
        open_lock.assert_called_once_with(self.lock)

    @patch('web.models_lock.Lock.open_lock', autospec=True, return_value=True)
    def test_integration_operator_keeps_global_lock_access_and_post_requirement(self, open_lock):
        operator = User.objects.create_user(username='scope-integrations')
        operator.groups.add(Group.objects.create(name='project_integrations'))
        self.client.force_login(operator)
        url = reverse('projects-integrations-locks-open')
        self.assertEqual(self.client.get(url, {'obj_id': self.other_lock.pk}).status_code, 405)
        self.assertEqual(self.client.post(url, {'obj_id': self.other_lock.pk}).status_code, 200)
        open_lock.assert_called_once_with(self.other_lock)

    @patch('web.models_lock.Lock.set_code', autospec=True)
    def test_select_all_submits_master_code_to_both_project_locks(self, set_code):
        second_lock = Lock.objects.create(
            uuid='scope-second-lock', project_uuid=self.project.uuid, last_update=timezone.now(),
        )
        response = self.client.post(reverse('lock-set-action-by-project'), {
            'action': '2', 'code': '123456', 'name': 'Test code',
            'ini_date': '2026-12-23', 'end_date': '2026-12-30',
            'ch_0': 'on', f'ch_{self.lock.pk}': 'on', f'ch_{second_lock.pk}': 'on',
        })
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'web/locks-by-project/locks-content.html')
        self.assertCountEqual(
            [operation.args[0] for operation in set_code.call_args_list], [self.lock, second_lock],
        )
        for operation in set_code.call_args_list:
            self.assertEqual(operation.args[1], '123456')

        page = self.client.get(reverse('locks-by-project2'))
        self.assertContains(page, 'id="check-all"')
        self.assertNotContains(page, 'name="ch_0"')

    @patch('web.models_lock.Lock.set_code')
    def test_mixed_project_batch_is_rejected_before_acting(self, set_code):
        response = self.client.post(reverse('lock-set-action-by-project'), {
            'action': '2', 'ch_0': 'on', f'ch_{self.lock.pk}': '1', f'ch_{self.other_lock.pk}': '1',
        })
        self.assertEqual(response.status_code, 404)
        set_code.assert_not_called()

    @patch('web.models_lock.Lock.set_code')
    def test_room_credentials_require_an_authorized_lock(self, set_code):
        details = self.client.get(reverse('room-lock-details'), {'obj_id': self.other_lock.pk})
        add_code = self.client.post(reverse('room-lock-add-code'), {'lock_id': self.other_lock.pk})
        self.assertEqual(details.status_code, 404)
        self.assertEqual(add_code.status_code, 404)
        set_code.assert_not_called()

    def test_autosave_checks_ownership_in_each_route(self):
        for method, url in (
            ('get', '/web/autosave_field/'), ('get', '/contents/autosave_field/'),
            ('post', '/contents/autosave_field_post/'), ('get', '/pwa/autosave_field/'),
        ):
            with self.subTest(url=url):
                send = getattr(self.client, method)
                foreign = {'model_name': 'guest.guest', 'obj_id': self.other_guest.pk, 'field': 'name', 'value': 'Denied'}
                self.assertEqual(send(url, foreign).status_code, 404)
                self.assertEqual(send(url, {**foreign, 'obj_id': self.guest.pk, 'value': 'Allowed'}).status_code, 200)
        self.guest.refresh_from_db()
        self.other_guest.refresh_from_db()
        self.assertEqual(self.guest.name, 'Allowed')
        self.assertNotEqual(self.other_guest.name, 'Denied')

    def test_autosave_cannot_change_membership_or_reassign_guest(self):
        self.assertEqual(self.client.get('/web/autosave_fields/', {
            'model_name': 'web.projectuser', 'obj_id': self.membership.pk, 'field_project_uuid': self.other.uuid,
        }).status_code, 403)
        self.assertEqual(self.client.get('/contents/autosave_field/', {
            'model_name': 'guest.guest', 'obj_id': self.guest.pk, 'field': 'project_id', 'value': self.other.uuid,
        }).status_code, 403)
        self.membership.refresh_from_db()
        self.guest.refresh_from_db()
        self.assertEqual(self.membership.project_uuid, self.project.uuid)
        self.assertEqual(self.guest.project_id, self.project.uuid)

    def test_guest_room_and_lock_must_belong_to_same_project(self):
        self.assertTrue(self.guest.can_open_lock(self.lock))
        self.assertFalse(self.guest.can_open_lock(self.other_lock))


class GenericModelProtectionTests(SimpleTestCase):
    @patch('web.auto_delete.get_object_or_404')
    def test_autoremove_rejects_auth_and_sessions_before_object_lookup(self, lookup):
        models = (
            'auth.User', 'auth.Group', 'auth.Permission', 'auth.User_groups',
            'auth.User_user_permissions', 'auth.Group_permissions', 'sessions.Session',
        )
        users = (User(username='editor'), User(username='admin', is_superuser=True))
        url = reverse('autoremove_obj')
        for user in users:
            with patch('django.contrib.auth.middleware.get_user', return_value=user):
                for model_name in models:
                    with self.subTest(user=user, model_name=model_name):
                        response = self.client.post(url, {'model_name': model_name, 'obj_id': '1'})
                        self.assertEqual(response.status_code, 400)
        lookup.assert_not_called()

    @patch('padword.commons.apps.get_model')
    def test_generic_helpers_never_resolve_session_models(self, get_model):
        for app in ('sessions', ' SESSIONS '):
            with self.subTest(app=app):
                self.assertIsNone(get_or_none_str(app, 'Session', 'test'))
                self.assertIsNone(create_obj_str(app, 'session'))
        get_model.assert_not_called()


class DjangoSessionLifecycleTests(TestCase):
    def test_user_lookup_for_related_fields_remains_available(self):
        user = User.objects.create_user(username='project-manager')
        self.assertEqual(get_or_none_str('auth', 'User', user.pk), user)

    def test_project_selection_and_logout_use_normal_django_sessions(self):
        user = User.objects.create_user(username='session-test', is_superuser=True)
        self.client.force_login(user)
        key = self.client.session.session_key

        response = self.client.get(reverse('set-project', args=['test-project']))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['project'], 'test-project')
        self.assertTrue(Session.objects.filter(pk=key).exists())

        self.client.post(reverse('auth_logout'))
        self.assertFalse(Session.objects.filter(pk=key).exists())


class DownloadLogTests(SimpleTestCase):
    password = 'Test-only log download password'

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base_path = Path(directory.name)
        self.archive_path = self.base_path / 'archive'
        self.archive_path.mkdir()
        (self.base_path / 'logs.txt').write_bytes(b'current log\n')
        (self.archive_path / 'logs.txt.1').write_bytes(b'rotated log\n')
        (self.archive_path / 'cron2.log.gz').write_bytes(b'cron log\n')
        configuration = self.settings(
            BASE_DIR=self.base_path,
            LOGPATH=self.archive_path,
            LOG_DOWNLOAD_PASSWORD_HASH=make_password(self.password),
        )
        configuration.enable()
        self.addCleanup(configuration.disable)
        self.url = reverse('download-log')

    def test_anonymous_user_is_redirected_to_login(self):
        for request in (self.client.get, self.client.post):
            response = request(self.url, {'name': 'logs.txt'})
            self.assertRedirects(response, reverse('auth_login'), fetch_redirect_response=False)

    @patch('django.contrib.auth.middleware.get_user', return_value=User(username='staff', is_staff=True))
    def test_staff_user_cannot_download_logs(self, _get_user):
        for request in (self.client.get, self.client.post):
            response = request(self.url, {'name': 'logs.txt', 'password': self.password})
            self.assertEqual(response.status_code, 403)

    @patch('django.contrib.auth.middleware.get_user', return_value=User(username='root', is_superuser=True))
    def test_get_only_renders_the_confirmation_form(self, _get_user):
        response = self.client.get(self.url, {'name': 'logs.txt', 'password': self.password})

        self.assertContains(response, 'type="password"')
        self.assertFalse(response.streaming)
        self.assertNotContains(response, 'current log')
        self.assertIn('no-store', response['Cache-Control'])

    @patch('django.contrib.auth.middleware.get_user', return_value=User(username='root', is_superuser=True))
    def test_superuser_can_download_current_and_archived_logs(self, _get_user):
        client = Client(enforce_csrf_checks=True)
        client.get(self.url, {'name': 'logs.txt'}, secure=True)
        for name, contents in (
            ('logs.txt', b'current log\n'),
            ('logs.txt.1', b'rotated log\n'),
            ('cron2.log.gz', b'cron log\n'),
        ):
            with self.subTest(name=name):
                with self.assertLogs('padword.log_download', level='INFO') as audit:
                    response = client.post(self.url, {
                        'name': name,
                        'password': self.password,
                        'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
                    }, secure=True, HTTP_REFERER=f'https://testserver{self.url}')

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response['Content-Disposition'], f'attachment; filename="{name}"')
                self.assertIn('no-store', response['Cache-Control'])
                self.assertEqual(b''.join(response.streaming_content), contents)
                self.assertIn(f'file={name}', audit.output[0])

    @patch('django.contrib.auth.middleware.get_user', return_value=User(username='root', is_superuser=True))
    def test_post_requires_password_and_csrf_token(self, _get_user):
        for password in ('', 'incorrect'):
            response = self.client.post(self.url, {'name': 'logs.txt', 'password': password})
            self.assertEqual(response.status_code, 403)
            self.assertFalse(response.streaming)

        client = Client(enforce_csrf_checks=True)
        client.get(self.url, {'name': 'logs.txt'})
        response = client.post(self.url, {'name': 'logs.txt', 'password': self.password})
        self.assertTemplateUsed(response, 'csrf_error.html')
        self.assertFalse(response.streaming)

    @patch('django.contrib.auth.middleware.get_user', return_value=User(username='root', is_superuser=True))
    def test_downloads_are_disabled_without_a_configured_password(self, _get_user):
        with self.settings(LOG_DOWNLOAD_PASSWORD_HASH=''):
            response = self.client.post(self.url, {'name': 'logs.txt', 'password': self.password})
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.streaming)

    @patch('django.contrib.auth.middleware.get_user', return_value=User(username='root', is_superuser=True))
    def test_only_allowlisted_regular_log_files_can_be_downloaded(self, _get_user):
        unrelated = self.archive_path / 'other.txt'
        unrelated.write_bytes(b'not a log\n')
        (self.archive_path / 'logs.txt.2').symlink_to(unrelated)
        for name in ('other.txt', 'logs.txt.2', '../logs.txt', str(self.base_path / 'logs.txt')):
            with self.subTest(name=name):
                response = self.client.post(self.url, {'name': name, 'password': self.password})
                self.assertEqual(response.status_code, 404)
                self.assertFalse(response.streaming)


@override_settings(CRON_UPDATES_ENABLED=False)
class CronUpdatesDisabledTests(SimpleTestCase):
    def test_schedule_routes_are_unavailable(self):
        routes = (
            'project-set-avantio-schedule',
            'project-set-avaibook-schedule',
            'project-set-winhotel-schedule',
            'project-set-lock-schedule',
            'project-set-mews-schedule',
            'project-set-cloudbeds-schedule',
            'project-set-octorate-schedule',
            'project-set-cars-schedule',
            'wristbands-access-schedule',
        )
        for route in routes:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 503)

    @patch('padword.cron_jobs.subprocess.run')
    def test_direct_cron_update_does_not_run_the_script(self, run):
        with self.assertRaisesRegex(RuntimeError, 'Cron updates are temporarily disabled'):
            update_cron('12', '0', 'locks_tasks_schedule', 'test-project')

        run.assert_not_called()


@override_settings(CRON_UPDATES_ENABLED=True)
class CronUpdateTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        (self.base / 'padword').mkdir()
        self.config = self.base / 'padword' / 'cron_settings.py'
        manage_path = self.base / 'manage.py'
        manage_path.touch()
        self.settings_override = self.settings(
            BASE_DIR=self.base, CRONTAB_DJANGO_PROJECT_NAME='padword',
            CRONTAB_DJANGO_MANAGE_PATH=str(manage_path),
            CRONTAB_EXECUTABLE='/usr/bin/crontab',
        )
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

    @patch('padword.cron_jobs._run_crontab')
    @patch('padword.cron_jobs._read_crontab')
    def test_updating_one_job_preserves_other_entries_and_uses_exact_matching(self, read, run):
        unrelated = ('10 1 * * *', 'connector.cron.locks_tasks_schedule', [], {'project_uuid': 'hotel-10'})
        self.config.write_text(f'CRONJOBS = [{unrelated!r}]\n')
        external = b'15 8 * * * /example/unrelated-task\n'
        read.return_value = external

        update_cron('0', '00', 'locks_tasks_schedule', 'hotel-1')

        old_job, new_job = read_cron_jobs(self.config.read_bytes())
        self.assertEqual(old_job, unrelated)
        self.assertEqual(new_job[:4], (
            '0 0 * * *', 'connector.cron.locks_tasks_schedule', [], {'project_uuid': 'hotel-1'},
        ))
        installed = run.call_args.kwargs['input']
        self.assertTrue(installed.startswith(external + b'0 0 * * * '))

        read.return_value = installed
        update_cron('-1', '-1', 'locks_tasks_schedule', 'hotel-1')
        self.assertEqual(read_cron_jobs(self.config.read_bytes()), [unrelated])
        self.assertEqual(run.call_args.kwargs['input'], external)

    @patch('padword.cron_jobs.subprocess.run')
    def test_invalid_schedule_never_calls_crontab(self, run):
        for hour, minute, function, identifier in (
            ('24', '0', 'locks_tasks_schedule', 'hotel'),
            ('12', '60', 'locks_tasks_schedule', 'hotel'),
            ('*/0', '0', 'locks_tasks_schedule', 'hotel'),
            ('12', '0', 'unknown_schedule', 'hotel'),
            ('12', '0', 'locks_tasks_schedule', 'hotel\nother'),
        ):
            with self.subTest(hour=hour, minute=minute, function=function, identifier=identifier):
                with self.assertRaises(ValueError):
                    update_cron(hour, minute, function, identifier)
        run.assert_not_called()

    @patch('padword.cron_jobs._run_crontab')
    @patch('padword.cron_jobs._read_crontab', return_value=b'')
    def test_install_failure_restores_config(self, read, run):
        original = b'# Original formatting\nCRONJOBS = []\n'
        self.config.write_bytes(original)
        run.side_effect = [OSError('Installation failed'), None]
        with self.assertRaises(OSError):
            update_cron(12, 0, 'locks_tasks_schedule', 'hotel')
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(run.call_args.kwargs['input'], b'')

    def test_cron_settings_only_accept_literal_data(self):
        with self.assertRaises(ValueError):
            read_cron_jobs('CRONJOBS = list()')
        with self.assertRaises(ValueError):
            read_cron_jobs('from somewhere import anything\nCRONJOBS = []')


@override_settings(CRON_UPDATES_ENABLED=True)
class CronSchedulePermissionTests(TestCase):
    def setUp(self):
        self.manager = User.objects.create_user(username='cron-manager')
        self.manager.groups.add(Group.objects.create(name='project_manager'))
        owner = User.objects.create_user(username='other-cron-manager')
        now = timezone.now()
        self.project = Project.objects.create(uuid='own-cron-project', manager=self.manager, created_at=now, expiration=now)
        other = Project.objects.create(uuid='other-cron-project', manager=owner, created_at=now, expiration=now)
        self.schedule = ProjectLockUser.objects.create(project_uuid=self.project.uuid, created=now, last_refresh=now)
        self.other_schedule = ProjectLockUser.objects.create(project_uuid=other.uuid, created=now, last_refresh=now)
        self.url = reverse('project-set-lock-schedule')
        self.client.force_login(self.manager)

    @patch('padword.cron_jobs.CronUpdate.apply')
    def test_rejects_get_cross_project_and_mismatched_identifiers(self, apply):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(self.client.post(self.url, {'obj_id': self.other_schedule.pk, 'time': '12:00'}).status_code, 403)
        self.assertEqual(self.client.post(self.url, {
            'obj_id': self.schedule.pk, 'project_uuid': self.other_schedule.project_uuid, 'time': '12:00',
        }).status_code, 400)
        apply.assert_not_called()

    @patch('padword.cron_jobs.CronUpdate.apply')
    def test_manager_can_update_their_schedule_with_verified_project(self, apply):
        response = self.client.post(self.url, {'obj_id': self.schedule.pk, 'time': '00:00'})
        self.assertEqual(response.status_code, 200)
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.time_schedule_tasks, '00:00')
        apply.assert_called_once_with(0, 0, 'locks_tasks_schedule', self.project.uuid)

    @override_settings(CSRF_FAILURE_VIEW='django.views.csrf.csrf_failure')
    @patch('padword.cron_jobs.CronUpdate.apply')
    def test_schedule_post_requires_csrf(self, apply):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.manager)
        response = client.post(self.url, {'obj_id': self.schedule.pk, 'time': '12:00'})
        self.assertEqual(response.status_code, 403)
        apply.assert_not_called()

    @patch('padword.cron_jobs.CronUpdate.apply', side_effect=OSError('Installation failed'))
    def test_schedule_is_not_saved_when_crontab_fails(self, apply):
        with self.assertLogs('padword.cron_views', level='ERROR'):
            response = self.client.post(self.url, {'obj_id': self.schedule.pk, 'time': '12:00'})
        self.assertEqual(response.status_code, 503)
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.time_schedule_tasks, '')


class ProjectManagerAdminUserTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.project = Project.objects.create(
            name='Test project', uuid='test-project', created_at=now, expiration=now,
        )
        cls.supervisor = User.objects.create_user(username='test-supervisor')
        cls.supervisor.groups.add(Group.objects.create(name='project_manager_admin'))

    def setUp(self):
        self.client.force_login(self.supervisor)
        self.create_url = reverse('projects-manager-admin-project-user-create', args=[self.project.pk])
        self.users_url = reverse('projects-manager-admin-project-users', args=[self.project.pk])

    def test_share_text_language_links_stay_in_supervisor_workspace(self):
        share_text = {'ES': 'Entrada', 'EN': 'Entrance', 'FR': 'Entrée', 'DE': 'Eingang'}
        self.project.used_languages = ','.join(share_text)
        self.project.save(update_fields=['used_languages'])
        now = timezone.now()
        ProjectLockUser.objects.create(
            project_uuid=self.project.uuid, created=now, last_refresh=now,
            text_to_share=json.dumps(share_text),
        )
        details_url = reverse('projects-manager-admin-details', args=[self.project.pk])
        project_page = self.client.get(details_url)
        self.assertTemplateUsed(project_page, 'web/projects-manager-admin/project-details.html')

        for language, text in share_text.items():
            with self.subTest(language=language):
                language_url = f'{details_url}?lang={language}'
                self.assertContains(project_page, f'href="{language_url}"')
                response = self.client.get(language_url)
                self.assertContains(response, f'data-lang="{language}"')
                self.assertContains(response, f'>{text}</textarea>')

    def test_creates_user_and_associates_it_with_the_project(self):
        password = 'Example!Password37'
        guests_menu = Menu.objects.create(code='guests', name='Guests', url=reverse('guests-by-project'))
        response = self.client.post(self.create_url, {'username': 'new-user', 'password': password}, follow=True)

        self.assertRedirects(response, self.users_url)
        self.assertContains(response, '<td>new-user</td>', html=True)
        user = User.objects.get(username='new-user')
        self.assertTrue(user.check_password(password))
        self.assertTrue(user.groups.filter(name='projects').exists())
        membership = ProjectUser.objects.get(project_uuid=self.project.uuid, username=user.username)
        self.assertEqual(membership.menus, '')
        self.assertEqual(list(membership.menus_mod.values_list('menu__code', 'order')), [
            ('guests', 1), ('locks', 2), ('gateways', 3), ('keycard', 4),
        ])
        self.assertEqual(membership.menus_mod.first().menu_id, guests_menu.pk)
        self.assertEqual(
            [message.level for message in messages.get_messages(response.wsgi_request)], [messages.SUCCESS],
        )

        self.client.force_login(user)
        response = self.client.get(reverse('keycard-number-by-project'))
        for route in ('guests-by-project', 'locks-by-project2', 'gateways-by-project2', 'keycard-number-by-project'):
            self.assertContains(response, f'href="{reverse(route)}"')
        for route in ('bookings-by-project', 'guest-notifications'):
            self.assertNotContains(response, f'href="{reverse(route)}"')

    def test_retry_associates_an_existing_account_once_and_preserves_its_password(self):
        password = 'Example!Original74'
        user = User.objects.create_user(username='existing-user', password=password)
        data = {'username': user.username, 'password': 'Example!Replacement82', 'account_type': 'api'}

        for _attempt in range(2):
            response = self.client.post(self.create_url, data)
            self.assertRedirects(response, self.users_url, fetch_redirect_response=False)

        user.refresh_from_db()
        self.assertTrue(user.check_password(password))
        self.assertTrue(user.groups.filter(name='api').exists())
        memberships = ProjectUser.objects.filter(project_uuid=self.project.uuid, username=user.username)
        self.assertEqual(memberships.count(), 1)
        self.assertEqual(memberships.get().menus, 'orders;guests;notifications')

    def test_new_user_requires_a_password(self):
        response = self.client.post(self.create_url, {'username': 'new-user'})

        self.assertRedirects(response, self.users_url, fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(username='new-user').exists())
        self.assertEqual(
            [message.level for message in messages.get_messages(response.wsgi_request)], [messages.ERROR],
        )

    def test_failed_membership_rolls_back_the_new_account(self):
        with patch.object(ProjectUser.objects, 'create', side_effect=IntegrityError), self.assertLogs(
            'web.project_manager_admin_views', level='ERROR',
        ):
            response = self.client.post(self.create_url, {'username': 'new-user', 'password': 'Example!Password37'})

        self.assertRedirects(response, self.users_url, fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(username='new-user').exists())
        self.assertEqual(
            [message.level for message in messages.get_messages(response.wsgi_request)], [messages.ERROR],
        )
