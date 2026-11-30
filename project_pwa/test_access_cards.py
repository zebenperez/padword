import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from django.template.loader import get_template
from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from .models import ProjectPWA
from .views import _get_config, _get_content, _guest_pwa_data, _save_wizard_data, access, app, public


class AccessCardsTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.pwa = ProjectPWA(name='Alojamiento de prueba', project_uuid='project-uuid')

    def test_app_step_saves_the_template_and_preserves_its_text_when_switching(self):
        self.assertEqual(_get_config(self.pwa)['app_layout'], 'classic')
        request = self.factory.post('/', {
            'app_layout': 'cards',
            'room_access_hint': ' Toca la tarjeta ',
        })

        with patch.object(self.pwa, 'save'):
            _save_wizard_data(request, self.pwa, 'app')
            _save_wizard_data(self.factory.post('/', {'app_layout': 'classic'}), self.pwa, 'login')
            self.assertEqual(_get_config(self.pwa)['app_layout'], 'cards')
            _save_wizard_data(self.factory.post('/', {'app_layout': 'classic'}), self.pwa, 'app')

        self.assertEqual(_get_config(self.pwa)['app_layout'], 'classic')
        self.assertEqual(_get_content(self.pwa)['room_access_hint'], 'Toca la tarjeta')

    def test_renders_only_room_locks_after_sign_in_and_on_reload(self):
        self.pwa.config = {'app_layout': 'cards'}
        guest = SimpleNamespace(
            name='Nombre de prueba',
            project_id=self.pwa.project_uuid,
            room='101',
            room_obj=SimpleNamespace(alias='Habitación 101'),
            check_out=datetime(2026, 11, 30, 12, tzinfo=timezone.utc),
            get_locks=Mock(return_value=(
                SimpleNamespace(id=3, alias='Spa & piscina', room='*'),
                SimpleNamespace(id=1, alias='Puerta 101', room='101'),
            )),
        )
        url_kwargs = {'pwa_uuid': self.pwa.uuid}
        login = self.factory.post(
            reverse('project-pwa-access', kwargs=url_kwargs), {'code': 'example', 'room': '101'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        app_request = self.factory.get(reverse('project-pwa-app', kwargs=url_kwargs))
        public_request = self.factory.get(reverse('project-pwa-public', kwargs=url_kwargs))

        with patch.multiple(
            'project_pwa.views',
            _published_pwa=Mock(return_value=self.pwa),
            _current_guest=Mock(return_value=guest),
            _get_languages=Mock(return_value=['es']),
            _get_language=Mock(return_value='es'),
            _grant_guest_pwa_access=Mock(),
            _guest_is_valid_for_pwa=Mock(return_value=True),
        ), patch('project_pwa.views.Guest.check_valid_booking', return_value=guest), patch(
            'project_pwa.views.Lock.objects.filter',
        ) as lock_filter:
            lock_filter.return_value.order_by.return_value = (
                SimpleNamespace(id=1, alias='Puerta 101', room='101'),
                SimpleNamespace(id=2, alias='Baño & terraza', room='101'),
            )
            login_data = json.loads(access(login, self.pwa.uuid).content)
            fragment = login_data['access_cards_html']
            direct = app(app_request, self.pwa.uuid)
            welcome = public(public_request, self.pwa.uuid)

        guest.get_locks.assert_not_called()
        expected_query = call(project_uuid=self.pwa.project_uuid, room='101')
        self.assertEqual(lock_filter.call_args_list, [expected_query] * 3)
        self.assertContains(direct, fragment)
        self.assertContains(welcome, fragment)
        self.assertIn('Salida 30/11 12:00', fragment)
        self.assertIn('Puerta 101', fragment)
        self.assertIn('Baño &amp; terraza', fragment)
        self.assertNotIn('Spa', fragment)
        self.assertEqual([lock['id'] for lock in login_data['guest_data']['locks']], [1, 2])
        for lock_id in (1, 2):
            open_url = reverse('project-pwa-open-lock', kwargs={**url_kwargs, 'lock_id': lock_id})
            self.assertIn(f'data-open-url="{open_url}"', fragment)

    def test_room_cards_require_an_assigned_room(self):
        for room in ('', '*'):
            with self.subTest(room=room):
                guest = SimpleNamespace(room=room, room_obj=None)
                self.assertEqual(_guest_pwa_data(guest, room_only=True)['locks'], [])

    def test_wizard_preview_cards_have_no_open_actions(self):
        self.pwa.config = {'app_layout': 'cards'}
        wizard = get_template('project_pwa/wizard.html').render({
            'pwa': self.pwa,
            'step': 'app',
            'config': _get_config(self.pwa),
            'content': _get_content(self.pwa),
            'preview_guest_data': {'locks': [{'name': 'Puerta 101'}, {'name': 'Puerta del baño'}]},
        })
        self.assertIn('value="cards" selected', wizard)
        self.assertIn('Puerta 101', wizard)
        self.assertIn('Puerta del baño', wizard)
        self.assertNotIn('data-open-url="', wizard)
