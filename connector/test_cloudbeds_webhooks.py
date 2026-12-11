from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth.models import Group, User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from guest.models import Guest
from web.models import Project

from . import cloudbeds_lib, views
from .cloudbeds_auth import WEBHOOK_HEADER, property_token
from .models import ProjectCloudbedsUser


TEST_SECRET = 'fixture-cloudbeds-secret-with-32-characters'
TOKEN_HEADER = 'HTTP_X_PADWORD_CLOUDBEDS_TOKEN'


@override_settings(CLOUDBEDS_WEBHOOK_SECRET=TEST_SECRET, CLOUDBEDS_CLIENT_ID='901')
class CloudbedsWebhookTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.project = Project.objects.create(uuid='cloudbeds-webhook-project', created_at=now, expiration=now)
        cls.pcu = ProjectCloudbedsUser.objects.create(project_uuid=cls.project.uuid, property_id='100', token='fixture-token')

    def post_event(self, payload, property_id='100', token=None):
        token = property_token(TEST_SECRET.encode(), property_id) if token is None else token
        return self.client.post(reverse('cloudbeds-webhook'), payload, content_type='application/json', **{TOKEN_HEADER: token})

    @patch('connector.views.threading.Thread')
    def test_missing_bad_or_cross_property_token_is_rejected(self, thread):
        event = {'event': 'reservation/deleted', 'propertyID': 100, 'reservationId': '123'}
        for token in ('', 'f' * 64, property_token(TEST_SECRET.encode(), '200')):
            with self.subTest(token_length=len(token)), self.assertNumQueries(0):
                self.assertEqual(self.post_event(event, token=token).status_code, 401)
        thread.assert_not_called()

    @override_settings(CLOUDBEDS_WEBHOOK_SECRET='')
    @patch('connector.views.threading.Thread')
    def test_receiver_fails_closed_without_a_configured_secret(self, thread):
        self.assertEqual(self.post_event({'event': 'reservation/created', 'propertyID': 100}).status_code, 503)
        thread.assert_not_called()

    @patch('connector.views.threading.Thread')
    def test_authentic_delivery_queues_only_normalized_fields(self, thread):
        response = self.post_event({
            'event': 'reservation/accommodation_changed', 'propertyId_str': '100', 'propertyId': 100,
            'reservationId': '123', 'unused': 'unused webhook data',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(thread.call_args.kwargs['args'], (self.pcu.pk, self.project.uuid, {
            'event': 'reservation/accommodation_changed', 'propertyID': '100', 'reservationID': '123',
        }))
        thread.return_value.start.assert_called_once_with()

    @patch('connector.views.threading.Thread')
    def test_rejects_bad_payloads_before_dispatch(self, thread):
        for event in (
            {'event': 'reservation/deleted', 'propertyID': 100, 'reservationId': ''},
            {'event': 'reservation/deleted', 'propertyID': 100, 'propertyId_str': '200', 'reservationId': '123'},
            {'event': 'reservation/deleted', 'propertyID': 100, 'reservationId': [], 'reservationID': '123'},
            {'event': [], 'propertyID': 100},
        ):
            self.assertEqual(self.post_event(event).status_code, 400)
        self.assertEqual(self.post_event({'event': 'reservation/created', 'propertyID': 100, 'padding': 'a' * 65536}).status_code, 413)
        thread.assert_not_called()

    @patch('connector.views.threading.Thread')
    def test_unknown_property_and_duplicate_configuration_do_not_dispatch(self, thread):
        event = {'event': 'reservation/created', 'reservationID': '123'}
        self.assertEqual(self.post_event({**event, 'propertyID': 200}, '200').status_code, 404)
        ProjectCloudbedsUser.objects.create(project_uuid=self.project.uuid, property_id='100', token='other-fixture-token')
        self.assertEqual(self.post_event({**event, 'propertyID': 100}).status_code, 503)
        thread.assert_not_called()

    @patch('connector.views.threading.Thread')
    def test_disconnection_requires_matching_client_and_disabled_status(self, thread):
        event = {'event': cloudbeds_lib.APP_STATE_EVENT, 'propertyID': 100, 'newState': 'disabled'}
        self.assertEqual(self.post_event({**event, 'clientID': 902}).status_code, 204)
        self.assertEqual(self.post_event({**event, 'clientID': 901, 'newState': 'enabled'}).status_code, 204)
        thread.assert_not_called()
        self.assertEqual(self.post_event({**event, 'clientID': 901}).status_code, 200)
        thread.return_value.start.assert_called_once_with()

    @patch.object(Guest, 'delete_soft', autospec=True)
    def test_deletion_uses_exact_reservation_or_subreservation_of_its_project(self, delete_soft):
        now = timezone.now()
        def make_guest(ext_id, project_id):
            return Guest.objects.create(ext_id=ext_id, project_id=project_id, check_in=now, check_out=now)

        main = make_guest('123', self.project.uuid)
        sub = make_guest('123-2', self.project.uuid)
        make_guest('1234-2', self.project.uuid)
        make_guest('123-2', 'other-project')
        cloudbeds_lib.reservation_delete(self.pcu, '123')
        self.assertEqual({call.args[0].pk for call in delete_soft.call_args_list}, {main.pk, sub.pk})

    @patch('web.views.set_webhooks', return_value=['Suscripción autenticada'])
    def test_admin_registration_is_post_only(self, register):
        account = User.objects.create_user(username='cloudbeds-test-admin')
        account.groups.add(Group.objects.create(name='admins'))
        self.client.force_login(account)
        url = reverse('project-set-cloudbeds-webhooks')
        self.assertEqual(self.client.get(url, {'obj_id': self.pcu.pk}).status_code, 405)
        self.assertEqual(self.client.post(url, {'obj_id': self.pcu.pk}).status_code, 200)
        register.assert_called_once_with(self.pcu)

    def test_member_cannot_change_cloudbeds_property_mapping_via_autosave(self):
        self.client.force_login(User.objects.create_user(username='cloudbeds-test-member'))
        response = self.client.get('/web/autosave_field/', {
            'model_name': 'connector.projectcloudbedsuser', 'obj_id': self.pcu.pk, 'field': 'property_id', 'value': '200',
        })
        self.assertEqual(response.status_code, 403)
        self.pcu.refresh_from_db()
        self.assertEqual(self.pcu.property_id, '100')

    @patch('connector.views.cb_get_booking_list')
    def test_member_cannot_import_bookings_for_another_project(self, bookings):
        member = User.objects.create_user(username='cloudbeds-import-member')
        member.groups.add(Group.objects.create(name='projects'))
        self.client.force_login(member)
        response = self.client.get(reverse('cloudbeds-get-booking-list', args=[self.project.uuid]))
        self.assertEqual(response.status_code, 404)
        bookings.assert_not_called()

    @patch('connector.views.connections.close_all')
    @patch('connector.views.cb_manage_webhook_actions')
    def test_worker_does_not_dispatch_if_the_connection_was_reassigned(self, dispatch, close_connections):
        payload = {'event': 'reservation/deleted', 'propertyID': '100', 'reservationID': '123'}
        views.cloudbeds_manage_webhook(self.pcu.pk, 'other-project', payload)
        dispatch.assert_not_called()
        views.cloudbeds_manage_webhook(self.pcu.pk, self.project.uuid, payload)
        dispatch.assert_called_once_with(self.pcu, payload)


@override_settings(CLOUDBEDS_WEBHOOK_SECRET=TEST_SECRET)
class CloudbedsRegistrationTests(SimpleTestCase):
    @patch('connector.cloudbeds_lib.requests.post')
    def test_registration_sends_property_specific_header(self, post):
        post.return_value.json.return_value = {'success': True, 'subscriptionID': 'new'}
        cloudbeds_lib.Cloudbeds('fixture-token').set_webhook('reservation', 'created', '100', TEST_SECRET.encode())
        data = post.call_args.kwargs['data']
        self.assertEqual(data['authHeaderName'], WEBHOOK_HEADER)
        self.assertEqual(data['authHeaderValue'], property_token(TEST_SECRET.encode(), '100'))
        self.assertEqual(data['endpointUrl'], cloudbeds_lib.END_POINT_URL)
        self.assertFalse(post.call_args.kwargs['allow_redirects'])

    def test_registration_migrates_only_padword_subscriptions_after_replacements(self):
        def subscription(sub_id, property_id, event, url):
            entity, action = event.split('/')
            return {'id': sub_id, 'key': {'type': 'property', 'id': property_id},
                    'event': {'entity': entity, 'action': action}, 'subscriptionData': {'url': url}}

        client = Mock()
        url = cloudbeds_lib.END_POINT_URL
        client.get_webhook.return_value = {'success': True, 'data': [
            subscription('legacy', 100, 'reservation/created', url),
            subscription('current', 100, 'reservation/deleted', url),
            subscription('foreign-property', 200, 'reservation/created', url),
            subscription('foreign-url', 100, 'reservation/created', 'https://other.example/webhook'),
        ]}
        def set_webhook(entity, action, property_id, secret):
            self.assertEqual(property_id, '100')
            self.assertEqual(secret, TEST_SECRET.encode())
            return {'success': True, 'subscriptionID': 'current' if action == 'deleted' else f'{entity}-{action}'}

        client.set_webhook.side_effect = set_webhook
        client.delete_webhook.return_value = {'success': True}
        client.set_custom_field.return_value = {'success': True}
        with patch.object(cloudbeds_lib, 'Cloudbeds', return_value=client):
            cloudbeds_lib.set_webhooks(SimpleNamespace(property_id='100', token='fixture-token'))
        client.delete_webhook.assert_called_once_with('100', 'legacy')
        trace = [call[0] for call in client.method_calls]
        self.assertGreater(trace.index('delete_webhook'), max(i for i, method in enumerate(trace) if method == 'set_webhook'))

    def test_failed_registration_leaves_existing_subscriptions(self):
        client = Mock()
        client.get_webhook.return_value = {'success': True, 'data': [{
            'id': 'legacy', 'key': {'type': 'property', 'id': '100'},
            'event': {'entity': 'reservation', 'action': 'created'},
            'subscriptionData': {'url': cloudbeds_lib.END_POINT_URL},
        }]}
        client.set_webhook.return_value = {'success': False}
        with patch.object(cloudbeds_lib, 'Cloudbeds', return_value=client), self.assertRaises(cloudbeds_lib.CloudbedsAPIError):
            cloudbeds_lib.set_webhooks(SimpleNamespace(property_id='100', token='fixture-token'))
        client.delete_webhook.assert_not_called()
