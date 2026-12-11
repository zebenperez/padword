from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib import messages
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, User
from django.contrib.sessions.models import Session
from django.db import IntegrityError
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from padword.commons import create_obj_str, get_or_none_str, update_cron

from .models import Menu, Project, ProjectUser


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
        for method, path in self.routes:
            send = getattr(self.client, method)
            for model_name in ('auth.User', 'auth.Group', 'auth.Permission', 'sessions.Session', 'sessions.session'):
                with self.subTest(path=path, model_name=model_name):
                    response = send(path, {'model_name': model_name})
                    self.assertEqual(response.status_code, 403)


class GenericModelProtectionTests(SimpleTestCase):
    def test_autoremove_requires_login_before_model_lookup(self):
        for app in ('web', 'contents', 'pwa'):
            path = f'/{app}/autoremove_obj/'
            for model_name in ('web.Menu', 'auth.User', 'sessions.Session'):
                with self.subTest(path=path, model_name=model_name):
                    response = self.client.get(path, {'model_name': model_name, 'obj_id': '1'})
                    self.assertEqual(response.status_code, 401)

    def test_autoremove_rejects_auth_and_sessions_before_object_lookup(self):
        models = (
            'auth.User', 'auth.Group', 'auth.Permission', 'auth.User_groups',
            'auth.User_user_permissions', 'auth.Group_permissions', 'sessions.Session',
        )
        users = (User(username='editor'), User(username='admin', is_superuser=True))
        for app in ('web', 'contents', 'pwa'):
            path = f'/{app}/autoremove_obj/'
            for user in users:
                with patch('django.contrib.auth.middleware.get_user', return_value=user):
                    for model_name in models:
                        with self.subTest(path=path, user=user, model_name=model_name):
                            response = self.client.get(path, {'model_name': model_name, 'obj_id': '1'})
                            self.assertEqual(response.status_code, 403)

    @patch('padword.commons.apps.get_model')
    def test_generic_helpers_never_resolve_session_models(self, get_model):
        self.assertIsNone(get_or_none_str('sessions', 'Session', 'test'))
        self.assertIsNone(create_obj_str('sessions', 'session'))
        get_model.assert_not_called()


class DjangoSessionLifecycleTests(TestCase):
    def test_autoremove_only_deletes_allowed_objects_after_login(self):
        admin = User.objects.create_user(username='menu-admin', is_superuser=True)
        for app in ('web', 'contents', 'pwa'):
            with self.subTest(app=app):
                client = Client()
                menu = Menu.objects.create(name='Temporary menu')
                path = f'/{app}/autoremove_obj/'
                data = {'model_name': 'web.Menu', 'obj_id': menu.pk}
                self.assertEqual(client.get(path, data).status_code, 401)
                self.assertTrue(Menu.objects.filter(pk=menu.pk).exists())

                client.force_login(admin)
                self.assertEqual(client.get(path, data).status_code, 200)
                self.assertFalse(Menu.objects.filter(pk=menu.pk).exists())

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

    @patch('padword.commons.subprocess.run')
    def test_direct_cron_update_does_not_run_the_script(self, run):
        with self.assertRaisesRegex(RuntimeError, 'Cron updates are temporarily disabled'):
            update_cron('12', '0', 'locks_tasks_schedule', 'test-project')

        run.assert_not_called()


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
