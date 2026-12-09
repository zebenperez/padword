from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib import messages
from django.contrib.auth.models import Group, User
from django.db import IntegrityError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from padword.commons import update_cron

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
    def test_generic_autosave_routes_reject_auth_models(self, _get_user):
        for method, path in self.routes:
            send = getattr(self.client, method)
            for model_name in ('auth.User', 'auth.Group', 'auth.Permission'):
                with self.subTest(path=path, model_name=model_name):
                    response = send(path, {'model_name': model_name})
                    self.assertEqual(response.status_code, 403)


class DownloadLogTests(SimpleTestCase):
    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(reverse('download-log'), {'name': 'logs.txt'})

        self.assertRedirects(response, reverse('auth_login'), fetch_redirect_response=False)

    @patch('django.contrib.auth.middleware.get_user', return_value=User(username='staff', is_staff=True))
    def test_staff_user_cannot_download_logs(self, _get_user):
        response = self.client.get(reverse('download-log'), {'name': 'logs.txt'})

        self.assertEqual(response.status_code, 403)

    @patch('django.contrib.auth.middleware.get_user', return_value=User(username='root', is_superuser=True))
    def test_superuser_can_download_a_log(self, _get_user):
        with TemporaryDirectory() as directory, self.settings(BASE_DIR=directory, LOGPATH=directory):
            for name in ('logs.txt', 'logs.txt.1'):
                with self.subTest(name=name):
                    Path(directory, name).write_bytes(b'test log\n')
                    response = self.client.get(reverse('download-log'), {'name': name})

                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(b''.join(response.streaming_content), b'test log\n')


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
