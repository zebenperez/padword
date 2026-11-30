from datetime import timedelta
from unittest.mock import PropertyMock, patch

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from guest.models import Guest, GuestAccessLink
from web.models import Project, Room


class _KeyCodes:
    def __init__(self, keycodes):
        self.keycodes = keycodes

    def filter(self, **kwargs):
        locks = kwargs["lock__in"]
        return [keycode for keycode in self.keycodes if keycode.lock in locks]


class _Lock:
    def __init__(self, lock_id, alias):
        self.id = lock_id
        self.alias = alias
        self.room = ""
        self.uuid = "lock-{}".format(lock_id)


class _KeyCode:
    def __init__(self, lock, code):
        self.lock = lock
        self.lock_id = lock.id
        self.code = code


class KeycodesStatusTests(SimpleTestCase):
    def status_for(self, codes):
        first_lock = _Lock(1, "Habitación")
        second_lock = _Lock(2, "Entrada")
        locks = [first_lock, second_lock]
        guest = type("GuestWithLocks", (), {
            "get_locks": lambda self: locks,
            "keycodes": _KeyCodes([
                _KeyCode(first_lock, codes[0]),
                _KeyCode(second_lock, codes[1]),
            ]),
        })()
        return Guest.keycodes_status.fget(guest)

    def test_is_complete_only_when_every_lock_has_a_code(self):
        status = self.status_for(("1234", "1234"))

        self.assertEqual(status["status"], "complete")
        self.assertEqual(status["css_class"], "text-success")
        self.assertEqual(status["tooltip"], "Code: 1234")
        self.assertFalse(status["has_empty_code"])

    def test_is_partial_when_one_lock_is_missing_a_code(self):
        status = self.status_for(("1234", ""))

        self.assertEqual(status["status"], "partial")
        self.assertEqual(status["css_class"], "text-orange")
        self.assertEqual(status["tooltip"], "")
        self.assertTrue(status["has_empty_code"])

    def test_is_empty_when_no_lock_has_a_code(self):
        status = self.status_for(("", ""))

        self.assertEqual(status["status"], "empty")
        self.assertEqual(status["css_class"], "text-danger")
        self.assertEqual(status["tooltip"], "")
        self.assertTrue(status["has_empty_code"])


@override_settings(TIME_ZONE="UTC")
class InHouseDateFormattingTests(SimpleTestCase):
    def test_converts_server_date_to_project_timezone(self):
        project = Project(time_zone_name="Europe/Madrid")

        date = Guest._format_in_house_date("2026-01-15 12:00:00", project)

        self.assertEqual(date, "2026-01-15 13:00:00")

    def test_room_timezone_takes_precedence_over_project_timezone(self):
        project = Project(time_zone_name="Europe/Madrid")
        room = Room(time_zone_name="Atlantic/Canary")

        date = Guest._format_in_house_date("2026-07-15 12:00:00", project, room)

        self.assertEqual(date, "2026-07-15 13:00:00")


class GuestAccessLinkTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(
            uuid='project-short-link', name='Proyecto Corto',
        )
        self.guest = Guest.objects.create(
            UUID='guest-short-link', project_id='project-short-link',
        )

    def test_generation_is_stable_per_guest_and_target(self):
        expires_at = timezone.now() + timedelta(days=1)
        with patch.object(Guest, 'check_out_gmt', new_callable=PropertyMock, return_value=expires_at):
            first = GuestAccessLink.for_guest(
                self.guest, GuestAccessLink.Target.LEGACY
            )
            second = GuestAccessLink.for_guest(
                self.guest, GuestAccessLink.Target.LEGACY
            )

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(len(first.code), GuestAccessLink.CODE_LENGTH)
        self.assertEqual(
            first.absolute_url,
            'https://paddev.shidix.es/proyecto-corto/{}/'.format(first.code),
        )

    @override_settings(GUEST_LOCKS_URL='https://locks.example.test')
    def test_access_links_use_the_dedicated_guest_locks_url(self):
        link = GuestAccessLink.objects.create(
            guest=self.guest,
            target=GuestAccessLink.Target.LEGACY,
            code='DedicatedUrl',
            expires_at=timezone.now() + timedelta(days=1),
        )

        self.assertEqual(
            link.absolute_url,
            'https://locks.example.test/proyecto-corto/{}/'.format(link.code),
        )
        self.assertEqual(
            self.guest.legacy_pwa_link,
            'https://locks.example.test{}'.format(reverse(
                'guest-access-auto', kwargs={'guest_uuid': self.guest.UUID},
            )),
        )

    def test_resolves_legacy_link_to_the_existing_legacy_route(self):
        link = GuestAccessLink.objects.create(
            guest=self.guest,
            target=GuestAccessLink.Target.LEGACY,
            code='LegacyCode01',
            expires_at=timezone.now() + timedelta(days=1),
        )

        response = self.client.get(reverse(
            'guest-access-short-project',
            kwargs={'project_slug': 'proyecto-corto', 'code': link.code},
        ))

        self.assertRedirects(
            response,
            reverse('guest-access-auto', kwargs={'guest_uuid': self.guest.UUID}),
            fetch_redirect_response=False,
        )
        link.refresh_from_db()
        self.assertIsNotNone(link.last_used_at)

    def test_legacy_a_route_remains_available(self):
        link = GuestAccessLink.objects.create(
            guest=self.guest,
            target=GuestAccessLink.Target.LEGACY,
            code='OldRouteCode',
            expires_at=timezone.now() + timedelta(days=1),
        )

        response = self.client.get(reverse('guest-access-short', kwargs={'code': link.code}))

        self.assertRedirects(
            response,
            reverse('guest-access-auto', kwargs={'guest_uuid': self.guest.UUID}),
            fetch_redirect_response=False,
        )

    def test_resolves_project_pwa_link_to_the_stable_project_route(self):
        link = GuestAccessLink.objects.create(
            guest=self.guest,
            target=GuestAccessLink.Target.PROJECT_PWA,
            code='ProjectCode1',
            expires_at=timezone.now() + timedelta(days=1),
        )

        response = self.client.get(reverse('guest-access-short', kwargs={'code': link.code}))

        self.assertRedirects(
            response,
            reverse('project-pwa-project-access-auto', kwargs={
                'project_uuid': self.guest.project_id,
                'guest_uuid': self.guest.UUID,
            }),
            fetch_redirect_response=False,
        )

    def test_expired_and_revoked_links_are_not_resolved(self):
        expired = GuestAccessLink.objects.create(
            guest=self.guest,
            target=GuestAccessLink.Target.LEGACY,
            code='ExpiredCode1',
            expires_at=timezone.now() - timedelta(seconds=1),
        )

        response = self.client.get(reverse('guest-access-short', kwargs={'code': expired.code}))
        self.assertEqual(response.status_code, 404)

        revoked = GuestAccessLink.objects.create(
            guest=self.guest,
            target=GuestAccessLink.Target.PROJECT_PWA,
            code='RevokedCode1',
            expires_at=timezone.now() + timedelta(days=1),
            revoked_at=timezone.now(),
        )
        response = self.client.get(reverse('guest-access-short', kwargs={'code': revoked.code}))
        self.assertEqual(response.status_code, 404)

# Create your tests here.
