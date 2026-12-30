from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.http import HttpResponse
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.common_lib import get_guest
from bookings.models import Form, FormInstance, FormType, GuestUser
from connector.models import ProjectWinhotelUser, ProjectZktecoUser
from contents.models import Category
from guest.models import Guest
from user_remote.models import PWUser
from web.models import Project, ProjectUser


class ProjectSecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.projects = Group.objects.create(name='projects')
        cls.guests = Group.objects.create(name='guests')
        cls.project = Project.objects.create(uuid='security-project', time_zone_name='UTC', created_at=now, expiration=now)
        cls.other_project = Project.objects.create(uuid='other-project', time_zone_name='UTC', created_at=now, expiration=now)
        cls.member = User.objects.create_user(username='manager@example.test')
        cls.member.groups.add(cls.projects)
        ProjectUser.objects.create(username=cls.member.username, project_uuid=cls.project.uuid)
        cls.remote = PWUser.objects.create(
            uuid='remote-id', email=cls.member.username, api_token='test-only-credential',
            project_uuid=cls.project.uuid, created_at=now, updated_at=now,
        )
        cls.guest = Guest.objects.create(
            UUID='security-guest', project_id=cls.project.uuid, check_in=now, check_out=now,
        )
        cls.foreign_guest = Guest.objects.create(
            UUID='foreign-guest', project_id=cls.other_project.uuid, check_in=now, check_out=now,
        )

    @override_settings(REMOTE_PROJECT_LOGIN_ENABLED=True)
    def test_allowed_remote_login_uses_an_existing_project_and_valid_redirect(self):
        with self.settings(REMOTE_PROJECT_LOGIN_BINDINGS={
            self.remote.pk: (self.remote.uuid, self.project.uuid, self.member.pk),
        }):
            response = self.client.post(reverse('login'), {
                'project_uuid': self.project.uuid, 'user_uuid': self.remote.uuid, 'token': self.remote.api_token,
            })
        self.assertRedirects(response, reverse('bookings-by-project'), fetch_redirect_response=False)
        self.assertEqual(self.client.session['project'], self.project.uuid)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.member.pk)
        self.assertEqual(ProjectUser.objects.filter(username=self.member.username).count(), 1)

    @override_settings(REMOTE_PROJECT_LOGIN_ENABLED=True)
    def test_remote_login_requires_csrf(self):
        response = Client(enforce_csrf_checks=True).post(reverse('login'), {
            'project_uuid': self.project.uuid, 'user_uuid': self.remote.uuid, 'token': self.remote.api_token,
        })
        self.assertEqual(response.status_code, 403)

    @override_settings(REMOTE_PROJECT_LOGIN_ENABLED=True)
    def test_remote_identity_without_local_membership_is_denied(self):
        ProjectUser.objects.filter(username=self.member.username).delete()
        with self.settings(REMOTE_PROJECT_LOGIN_BINDINGS={
            self.remote.pk: (self.remote.uuid, self.project.uuid, self.member.pk),
        }):
            response = self.client.post(reverse('login'), {
                'project_uuid': self.project.uuid, 'user_uuid': self.remote.uuid, 'token': self.remote.api_token,
            })
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertFalse(ProjectUser.objects.filter(username=self.member.username).exists())

    @override_settings(REMOTE_PROJECT_LOGIN_ENABLED=True, REMOTE_PROJECT_LOGIN_BINDINGS={})
    def test_remote_identity_without_independent_approval_is_denied(self):
        response = self.client.post(reverse('login'), {
            'project_uuid': self.project.uuid, 'user_uuid': self.remote.uuid, 'token': self.remote.api_token,
        })
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('_auth_user_id', self.client.session)

    @override_settings(REMOTE_PROJECT_LOGIN_ENABLED=False)
    def test_remote_login_is_disabled_and_does_not_accept_get(self):
        self.assertEqual(self.client.get(reverse('login')).status_code, 405)
        self.assertEqual(self.client.post(reverse('login')).status_code, 403)

    def test_guest_login_and_existing_session_reject_mixed_privileges(self):
        guest_user, error = GuestUser.get_or_create_guest_user(self.guest.UUID, self.project.uuid, self.guest.pk)
        self.assertEqual(error, '')
        self.assertEqual(list(guest_user.groups.values_list('name', flat=True)), ['guests'])
        self.assertEqual(get_guest(guest_user.username, self.project.uuid), self.guest)
        reused_user, error = GuestUser.get_or_create_guest_user(self.guest.UUID, self.project.uuid, self.guest.pk)
        self.assertEqual(reused_user.pk, guest_user.pk)
        self.client.force_login(guest_user)
        guest_user.groups.add(self.projects)
        self.assertEqual(self.client.get(reverse('bookings-by-project')).status_code, 403)
        rejected_user, error = GuestUser.get_or_create_guest_user(self.guest.UUID, self.project.uuid, self.guest.pk)
        self.assertIsNone(rejected_user)
        self.assertTrue(error)

    def test_guest_login_restores_the_missing_reservation_link(self):
        account = User.objects.create_user(username=f'guest_{self.guest.pk}')
        account.groups.add(self.guests)
        GuestUser.objects.create(guest_uuid=self.guest.UUID, project_uuid=self.project.uuid)

        for _ in range(2):
            guest_user, error = GuestUser.get_or_create_guest_user(self.guest.UUID, self.project.uuid, self.guest.pk)
            self.assertEqual(error, '')
            self.assertEqual(guest_user, account)

        self.assertEqual(get_guest(account.username, self.project.uuid), self.guest)
        self.assertEqual(GuestUser.objects.filter(username=account.username).count(), 1)

    def test_other_project_integrations_are_denied_before_contacting_the_provider(self):
        ProjectWinhotelUser.objects.create(project_uuid=self.other_project.uuid)
        ProjectZktecoUser.objects.create(project_uuid=self.other_project.uuid)
        self.client.force_login(self.member)
        with patch('connector.views.wh_get_booking_range_list') as winhotel, patch('connector.views.zk_add_person') as zkteco:
            winhotel_url = reverse('winhotel-get-booking-list', args=[self.other_project.uuid])
            self.assertEqual(self.client.get(winhotel_url).status_code, 405)
            self.assertEqual(self.client.post(winhotel_url).status_code, 404)
            self.assertEqual(self.client.post(reverse('zkteco-add-persons'), {'obj_id': self.foreign_guest.pk}).status_code, 404)
            winhotel.assert_not_called()
            zkteco.assert_not_called()

    def test_remote_profile_edit_keeps_token_out_of_the_response_and_preserves_it(self):
        admins = Group.objects.create(name='admins')
        admin = User.objects.create_user(username='remote-admin')
        admin.groups.add(admins)
        url = reverse('user-form')
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(url, {'obj_id': self.remote.pk}).status_code, 403)
        self.client.force_login(admin)
        response = self.client.get(url, {'obj_id': self.remote.pk})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.remote.api_token)
        response = self.client.post(url, {
            'obj_id': self.remote.pk, 'uuid': self.remote.uuid, 'email': self.remote.email,
            'project_uuid': self.project.uuid, 'name': 'Updated profile', 'api_token': '',
        })
        self.assertRedirects(response, reverse('users'), fetch_redirect_response=False)
        token = self.remote.api_token
        self.remote.refresh_from_db()
        self.assertEqual(self.remote.name, 'Updated profile')
        self.assertEqual(self.remote.api_token, token)


class ProjectOrderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.member = User.objects.create_user(username='tpv-project-member')
        cls.member.groups.add(Group.objects.create(name='projects'))
        projects = (
            Project.objects.create(uuid='tpv-project', time_zone_name='UTC', created_at=now, expiration=now),
            Project.objects.create(uuid='tpv-other-project', time_zone_name='UTC', created_at=now, expiration=now),
        )
        ProjectUser.objects.create(username=cls.member.username, project_uuid=projects[0].uuid)
        for index, project in enumerate(projects):
            category = Category.objects.create(uuid=f'tpv-category-{index}', project_uuid=project.uuid, created_at=now, updated_at=now)
            form_type = FormType.objects.create(name='TPV', code='tpv', project_uuid=project.uuid, order=True)
            form = Form.objects.create(uuid=f'tpv-form-{index}', name='TPV', category=category.uuid, form_type=form_type)
            order = FormInstance.objects.create(form_uuid=form.uuid, date=now, send_date=now)
            if index == 0:
                cls.order = order
            else:
                cls.other_order = order

    def setUp(self):
        self.client.force_login(self.member)

    def test_project_member_can_export_a_ticket_without_an_additional_permission(self):
        response = self.client.get(reverse('orders-export-csv'), {'s-id': self.order.pk})
        self.assertContains(response, f'{self.order.pk} (')
        self.assertEqual(response['Content-Type'], 'text/csv; charset=utf-8')

    @patch('bookings.tpv_orders_views.render', return_value=HttpResponse())
    def test_order_detail_uses_active_project(self, render):
        url = reverse('orders-view')
        self.assertEqual(self.client.get(url, {'obj_id': self.other_order.pk}).status_code, 404)
        render.assert_not_called()
        self.assertEqual(self.client.get(url, {'obj_id': self.order.pk}).status_code, 200)
