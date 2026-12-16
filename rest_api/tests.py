from datetime import datetime, time, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from guest.models import Guest
from vehicle_access.models import PlateType
from web.models import Project, ProjectUser, Room
from web.models_lock import Lock


class GuestByLockTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model().objects.create_user(username='guest-api-user')
        cls.token = Token.objects.create(user=user)
        cls.membership = ProjectUser.objects.create(username=user.username, project_uuid='project-a')
        Room.objects.create(uuid='room-a', number='101', project_uuid='project-a')
        Room.objects.create(uuid='room-b', number='101', project_uuid='project-b')
        check_in = datetime(2024, 1, 1, tzinfo=timezone.utc)
        check_out = datetime(2024, 1, 2, tzinfo=timezone.utc)
        for project in ('project-a', 'project-b'):
            Project.objects.create(uuid=project, created_at=check_in, expiration=check_out)
            Lock.objects.create(uuid='21257934', room='101', project_uuid=project, last_update=check_in)
            Guest.objects.create(
                UUID=f'guest-{project}', ext_id=f'reservation-{project}', project_id=project,
                room='101', check_in=check_in, check_out=check_out,
            )
        Lock.objects.create(uuid='foreign-lock', room='101', project_uuid='project-b', last_update=check_in)

    def setUp(self):
        self.url = reverse('guest-by-lock')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token.key}')

    def test_returns_the_same_reservation_payload_as_lookup_by_external_id(self):
        response = self.client.get(self.url, {'lock_id': '21257934'})
        by_ext_id = self.client.get(
            reverse('guest-get-guest-by-ext-id'), {'ext_id': 'reservation-project-a'}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['UUID'], 'guest-project-a')
        self.assertEqual(response.data, by_ext_id.data)

    def test_returns_the_reservation_with_the_latest_check_in(self):
        Guest.objects.create(
            UUID='latest-guest', project_id='project-a', room='101',
            check_in=datetime(2024, 2, 1, tzinfo=timezone.utc),
            check_out=datetime(2024, 2, 2, tzinfo=timezone.utc),
        )

        response = self.client.get(self.url, {'lock_id': '21257934'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['UUID'], 'latest-guest')

    def test_ignores_deleted_reservations_and_reservations_in_other_projects(self):
        Guest.objects.filter(project_id='project-a').update(deleted=True)

        response = self.client.get(self.url, {'lock_id': '21257934', 'project_uuid': 'project-b'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {'error': True, 'msg': 'Guest not found!'})

    def test_ignores_locks_outside_the_authenticated_project(self):
        for lock_id in ('foreign-lock', 'unknown-lock'):
            with self.subTest(lock_id=lock_id):
                response = self.client.get(self.url, {'lock_id': lock_id})
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response.data, {'error': True, 'msg': 'Guest not found!'})

    def test_requires_the_room_to_exist_in_the_authenticated_project(self):
        Room.objects.filter(project_uuid='project-a').delete()

        response = self.client.get(self.url, {'lock_id': '21257934'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {'error': True, 'msg': 'Guest not found!'})

    def test_ignores_unassigned_and_shared_locks(self):
        for number in ('', '*'):
            with self.subTest(number=number):
                Lock.objects.filter(project_uuid='project-a').update(room=number)
                Room.objects.filter(project_uuid='project-a').update(number=number)
                Guest.objects.filter(project_id='project-a').update(room=number)

                response = self.client.get(self.url, {'lock_id': '21257934'})

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response.data, {'error': True, 'msg': 'Guest not found!'})

    def test_returns_not_found_without_a_project_membership(self):
        self.membership.delete()

        response = self.client.get(self.url, {'lock_id': '21257934'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {'error': True, 'msg': 'Guest not found!'})

    def test_rejects_invalid_lock_id(self):
        for params in ({}, {'lock_id': ' '}, {'lock_id': '1' * 256}):
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('lock_id', response.data)

    def test_requires_authentication(self):
        self.client.credentials()

        response = self.client.get(self.url, {'lock_id': '21257934'})

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class GuestBookingDateTests(APITestCase):
    requested_at = datetime(2026, 12, 14, 14, tzinfo=timezone.utc)

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username='guest-create-dates')
        cls.project = Project.objects.create(
            uuid='project-dates', created_at=cls.requested_at, expiration=cls.requested_at,
        )
        ProjectUser.objects.create(username=cls.user.username, project_uuid=cls.project.uuid)

    def setUp(self):
        self.client.force_authenticate(user=self.user)
        patcher = patch.object(Guest, 'add_all_key_code', return_value='')
        self.add_key_code = patcher.start()
        self.addCleanup(patcher.stop)

    def create_guest(self, check_in, check_out, requested_at=None):
        with patch('rest_api.views.timezone.now', return_value=requested_at or self.requested_at):
            return self.client.post(reverse('guest-list'), {
                'name': 'Ana', 'language': 'es', 'mobile': '600123456', 'room': '101',
                'check_in': check_in, 'check_out': check_out,
            }, format='multipart')

    def update_guest(self, guest, **changes):
        with patch('rest_api.views.timezone.now', return_value=self.requested_at):
            return self.client.put(reverse('guest-detail', args=[guest.UUID]), changes, format='multipart')

    def test_rejects_dates_that_violate_the_booking_window(self):
        cases = [
            ('14:01', '13:59', 'Check-out must be after the request time.'),
            ('14:01', '14:00', 'Check-out must be after the request time.'),
            ('14:02', '14:01', 'Check-out must be after check-in.'),
            ('14:01', '14:01', 'Check-out must be after check-in.'),
        ]
        for check_in, check_out, message in cases:
            with self.subTest(check_in=check_in, check_out=check_out):
                response = self.create_guest(f'2026-12-14 {check_in}', f'2026-12-14 {check_out}')

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.data, {'error': 'true', 'msg': message})

        self.assertFalse(Guest.objects.exists())
        self.add_key_code.assert_not_called()

    def test_rejects_check_in_more_than_five_minutes_before_request(self):
        response = self.create_guest(
            '2026-12-14 13:55', '2026-12-14 15:00',
            requested_at=self.requested_at.replace(second=1),
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['msg'], 'Check-in cannot be more than 5 minutes before the request time.')
        self.assertFalse(Guest.objects.exists())
        self.add_key_code.assert_not_called()

    def test_accepts_check_in_up_to_five_minutes_before_request(self):
        cases = [
            ('13:55', self.requested_at),
            ('14:00', self.requested_at.replace(second=1)),
        ]
        for check_in, requested_at in cases:
            with self.subTest(check_in=check_in, requested_at=requested_at):
                response = self.create_guest(
                    f'2026-12-14 {check_in}', '2026-12-14 15:00', requested_at=requested_at,
                )

                self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
                self.assertTrue(Guest.objects.filter(UUID=response.data['UUID']).exists())

    def test_accepts_dates_strictly_in_the_future(self):
        response = self.create_guest('2026-12-14 14:01', '2026-12-14 14:02')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertTrue(Guest.objects.filter(UUID=response.data['UUID']).exists())

    def test_uses_the_project_fixed_offset_and_the_room_timezone_when_set(self):
        Project.objects.filter(pk=self.project.pk).update(time_zone='+01:00')
        check_in, check_out = '2026-12-14 14:30', '2026-12-14 15:30'

        response = self.create_guest(check_in, check_out)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        Room.objects.create(number='101', project_uuid=self.project.uuid, time_zone_name='Atlantic/Canary')
        response = self.create_guest(check_in, check_out)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

    def test_handles_a_negative_fractional_project_offset(self):
        Project.objects.filter(pk=self.project.pk).update(time_zone='-04:50')

        response = self.create_guest('2026-12-14 09:24', '2026-12-14 10:00')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['msg'], 'Check-in cannot be more than 5 minutes before the request time.')

        response = self.create_guest('2026-12-14 09:25', '2026-12-14 10:00')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

    def test_rejects_ambiguous_and_nonexistent_local_times(self):
        Project.objects.filter(pk=self.project.pk).update(time_zone_name='Europe/Madrid')
        requested_at = datetime(2026, 3, 28, 12, tzinfo=timezone.utc)
        cases = [
            ('2026-03-29 02:30', '2026-03-29 04:00'),
            ('2026-10-25 01:00', '2026-10-25 02:30'),
        ]
        for check_in, check_out in cases:
            with self.subTest(check_in=check_in, check_out=check_out):
                response = self.create_guest(check_in, check_out, requested_at=requested_at)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('unambiguous local times', response.data['msg'])

        self.assertFalse(Guest.objects.exists())
        self.add_key_code.assert_not_called()

    def test_update_validates_requested_dates_against_the_stored_date(self):
        guest = Guest.objects.create(
            UUID='reservation-to-update', project_id=self.project.uuid, name='Ana', room='101',
            check_in=datetime(2026, 12, 14, 15, tzinfo=timezone.utc),
            check_out=datetime(2026, 12, 14, 16, tzinfo=timezone.utc),
        )
        cases = [
            ('check_in', '2026-12-14 13:54', 'Check-in cannot be more than 5 minutes before the request time.'),
            ('check_out', '2026-12-14 14:00', 'Check-out must be after the request time.'),
            ('check_out', '2026-12-14 15:00', 'Check-out must be after check-in.'),
            ('check_in', '2026-12-14 17:00', 'Check-out must be after check-in.'),
        ]
        for field, value, message in cases:
            with self.subTest(field=field, value=value):
                response = self.update_guest(guest, name='Otro nombre', **{field: value})

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.data, {'error': 'true', 'msg': message})

        guest.refresh_from_db()
        self.assertEqual(guest.name, 'Ana')
        self.assertEqual(guest.check_in, datetime(2026, 12, 14, 15, tzinfo=timezone.utc))
        self.assertEqual(guest.check_out, datetime(2026, 12, 14, 16, tzinfo=timezone.utc))

        response = self.update_guest(guest, check_out='2026-12-14 17:00')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        guest.refresh_from_db()
        self.assertEqual(guest.check_in, datetime(2026, 12, 14, 15, tzinfo=timezone.utc))
        self.assertEqual(guest.check_out, datetime(2026, 12, 14, 17, tzinfo=timezone.utc))

        response = self.update_guest(guest, check_in='2026-12-14 13:55')

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        guest.refresh_from_db()
        self.assertEqual(guest.check_in, datetime(2026, 12, 14, 13, 55, tzinfo=timezone.utc))

    def test_update_validates_dates_in_the_destination_room_before_changing_it(self):
        Room.objects.create(number='202', project_uuid=self.project.uuid, time_zone_name='Europe/Madrid')
        guest = Guest.objects.create(
            UUID='reservation-to-move', project_id=self.project.uuid, room='101',
            check_in=datetime(2026, 12, 14, 16, tzinfo=timezone.utc),
            check_out=datetime(2026, 12, 14, 18, tzinfo=timezone.utc),
        )
        with patch.object(Guest, 'change_room') as change_room:
            response = self.update_guest(guest, room='202', check_in='2026-12-14 14:54')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['msg'], 'Check-in cannot be more than 5 minutes before the request time.')
        change_room.assert_not_called()

    def test_update_allows_other_changes_when_booking_dates_stay_the_same(self):
        guest = Guest.objects.create(
            UUID='reservation-already-started', project_id=self.project.uuid, name='Ana',
            check_in=datetime(2026, 12, 14, 12, tzinfo=timezone.utc),
            check_out=datetime(2026, 12, 15, 11, tzinfo=timezone.utc),
        )

        response = self.update_guest(guest, name='Ana María', check_in='2026-12-14 12:00')

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        guest.refresh_from_db()
        self.assertEqual(guest.name, 'Ana María')
        self.assertEqual(guest.check_in, datetime(2026, 12, 14, 12, tzinfo=timezone.utc))


class GuestVehicleResponseTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username='guest-vehicle-user')
        ProjectUser.objects.create(username=cls.user.username, project_uuid='project-a')
        cls.plate_type = PlateType.objects.create(
            code='01', name='Acceso diurno', ini_hour=time(8), end_hour=time(20),
        )

    def setUp(self):
        self.client.force_authenticate(user=self.user)

    def test_create_returns_both_plate_fields_after_saving_the_vehicle(self):
        requested_at = datetime(2024, 1, 1, 11, tzinfo=timezone.utc)
        with patch('rest_api.views.timezone.now', return_value=requested_at), patch.object(
            Guest, 'add_all_key_code', return_value='',
        ):
            response = self.client.post(reverse('guest-list'), {
                'name': 'Ana',
                'language': 'es',
                'mobile': '600123456',
                'room': '101',
                'check_in': '2024-01-01 12:00',
                'check_out': '2024-01-02 12:00',
                'plate': '1234 ABC',
                'plate_type': self.plate_type.code,
            }, format='multipart')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data['plates'], '1234 ABC')
        self.assertEqual(response.data['cars'], [{
            'plate': '1234 ABC',
            'plate_type': {
                'code': '01', 'name': 'Acceso diurno',
                'ini_hour': '08:00:00', 'end_hour': '20:00:00',
            },
        }])

    def test_list_preserves_legacy_plates_and_includes_untyped_vehicles(self):
        guest_fields = {
            'project_id': 'project-a',
            'check_in': datetime(2024, 1, 1, tzinfo=timezone.utc),
            'check_out': datetime(2024, 1, 2, tzinfo=timezone.utc),
        }
        guest = Guest.objects.create(UUID='with-vehicle', **guest_fields)
        guest.add_plate('5678 DEF')
        Guest.objects.create(UUID='without-vehicles', **guest_fields)

        response = self.client.get(reverse('guest-list'))

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        guests = {item['UUID']: item for item in response.data}
        self.assertEqual(guests['with-vehicle']['plates'], '5678 DEF')
        self.assertEqual(guests['with-vehicle']['cars'], [
            {'plate': '5678 DEF', 'plate_type': None},
        ])
        self.assertEqual(guests['without-vehicles']['plates'], '')
        self.assertEqual(guests['without-vehicles']['cars'], [])
