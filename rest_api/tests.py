from datetime import datetime, time, timezone
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from guest.lock_tasks_jobs import run_lock_tasks_job
from guest.models import BackgroundJob, Guest
from vehicle_access.models import PlateType
from web.models import Project, ProjectUser, Room
from web.models_lock import Lock, LockCron
from web.ttlock import TTlockAPIError


class LockTasksScheduleTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        now = datetime(2026, 12, 17, tzinfo=timezone.utc)
        cls.user = get_user_model().objects.create_user(username='locks-scheduler')
        cls.api_group = Group.objects.create(name='api')
        cls.user.groups.add(cls.api_group)
        cls.token = Token.objects.create(user=cls.user)
        for project_uuid in ('project-a', 'project-b'):
            Project.objects.create(uuid=project_uuid, created_at=now, expiration=now)
        ProjectUser.objects.create(username=cls.user.username, project_uuid='project-a')
        cls.lock = Lock.objects.create(uuid='lock-a', project_uuid='project-a', last_update=now)
        cls.foreign_lock = Lock.objects.create(uuid='lock-b', project_uuid='project-b', last_update=now)
        params = '123456;Prueba;2026-12-17 12:00:00;2026-12-18 12:00:00'
        cls.task = LockCron.objects.create(
            task='ADD CODE', project_uuid='project-a', lock_list=f'{cls.lock.pk};', params=params,
        )
        cls.foreign_task = LockCron.objects.create(
            task='ADD CODE', project_uuid='project-b', lock_list=f'{cls.foreign_lock.pk};', params=params,
        )

    def setUp(self):
        self.url = reverse('lock-run-tasks')
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token.key}')

    def test_runs_pending_tasks_only_for_the_authenticated_project(self):
        with patch.object(Lock, 'set_code', autospec=True, return_value=123) as set_code:
            response = self.client.post(self.url)
            retry = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {'processed': 1, 'failed': 0})
        self.assertEqual(retry.data, {'processed': 0, 'failed': 0})
        set_code.assert_called_once()
        self.assertEqual(set_code.call_args.args[0].pk, self.lock.pk)
        self.task.refresh_from_db()
        self.foreign_task.refresh_from_db()
        self.assertTrue(self.task.done)
        self.assertFalse(self.foreign_task.done)

    def test_rejects_locks_from_other_projects_even_in_a_local_task(self):
        LockCron.objects.filter(pk=self.task.pk).update(lock_list=str(self.foreign_lock.pk))
        with patch.object(Lock, 'set_code') as set_code:
            response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual((response.data['processed'], response.data['failed']), (1, 1))
        self.assertIn(f'Cerradura {self.foreign_lock.pk} no disponible', response.data['report'])
        set_code.assert_not_called()

    def test_reports_a_failed_provider_result(self):
        error = TTlockAPIError(error_code=12, menssage='private provider detail')
        with patch.object(Lock, 'set_code', return_value=error):
            response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual((response.data['processed'], response.data['failed']), (1, 1))
        self.assertIn(f'TAREA [{self.task.pk}] ADD CODE', response.data['report'])
        self.assertIn('lock-a', response.data['report'])
        self.assertIn('código 12', response.data['report'])
        self.assertNotIn('private provider detail', response.data['report'])
        self.assertNotIn('123456', response.data['report'])

    def test_runs_card_tasks(self):
        LockCron.objects.filter(pk=self.task.pk).update(task='ADD CARD')
        with patch.object(Lock, 'add_card', return_value=123) as add_card:
            response = self.client.post(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {'processed': 1, 'failed': 0})
        add_card.assert_called_once()

    def test_requires_post_and_rejects_a_project_override(self):
        self.assertEqual(self.client.get(self.url).status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        response = self.client.post(self.url, {'project_uuid': 'project-b'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.task.refresh_from_db()
        self.assertFalse(self.task.done)

    def test_requires_a_token(self):
        self.client.credentials()
        self.assertEqual(self.client.post(self.url).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_requires_an_api_account(self):
        self.user.groups.remove(self.api_group)
        self.assertEqual(self.client.post(self.url).status_code, status.HTTP_403_FORBIDDEN)

    def test_requires_an_unambiguous_project_membership(self):
        ProjectUser.objects.create(username=self.user.username, project_uuid='project-b')
        self.assertEqual(self.client.post(self.url).status_code, status.HTTP_403_FORBIDDEN)
        ProjectUser.objects.filter(username=self.user.username).delete()
        self.assertEqual(self.client.post(self.url).status_code, status.HTTP_403_FORBIDDEN)

    def test_async_accepts_without_running_the_tasks(self):
        request_id = str(uuid4()).upper()
        with patch('connector.cron.locks_tasks_schedule') as schedule:
            response = self.client.post(
                self.url, HTTP_PREFER='wait=10, respond-async', HTTP_IDEMPOTENCY_KEY=request_id,
            )

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(response.data, {'request_id': request_id})
        job = BackgroundJob.objects.get(request_id=request_id.lower())
        self.assertEqual(job.job_type, BackgroundJob.TYPE_LOCK_TASKS)
        self.assertEqual(job.status, BackgroundJob.STATUS_PENDING)
        self.assertEqual(job.project_uuid, 'project-a')
        self.assertEqual(job.username, self.user.username)
        schedule.assert_not_called()

    def test_async_result_includes_the_task_and_lock_outcome(self):
        request_id = uuid4()
        Lock.objects.filter(pk=self.lock.pk).update(alias='Habitación 12')
        response = self.client.post(self.url, HTTP_PREFER='respond-async', HTTP_IDEMPOTENCY_KEY=str(request_id))
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)

        job = BackgroundJob.objects.get(request_id=request_id)
        with patch.object(Lock, 'set_code', side_effect=RuntimeError('provider detail with credentials')):
            run_lock_tasks_job(job)
        job.refresh_from_db()
        self.assertEqual(job.result['processed'], 1)
        self.assertEqual(job.result['failed'], 1)
        self.assertIn(f'TAREA [{self.task.pk}] ADD CODE', job.result['report'])
        self.assertIn('Habitación 12', job.result['report'])
        self.assertIn('no confirmó la operación', job.result['report'])
        self.assertNotIn('provider detail with credentials', job.webhook_body)
        self.assertNotIn('123456', job.result['report'])

    def test_async_requires_uuid_and_empty_body(self):
        for headers in ({}, {'HTTP_IDEMPOTENCY_KEY': 'invalid'}):
            with self.subTest(headers=headers):
                response = self.client.post(self.url, HTTP_PREFER='respond-async', **headers)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        response = self.client.generic(
            'POST', self.url, b'{}', 'application/json',
            HTTP_PREFER='respond-async', HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(BackgroundJob.objects.exists())

    def test_async_key_is_unique_per_project_including_after_completion(self):
        request_id = uuid4()
        headers = {'HTTP_PREFER': 'respond-async', 'HTTP_IDEMPOTENCY_KEY': str(request_id)}
        first = self.client.post(self.url, **headers)
        job = BackgroundJob.objects.get(request_id=request_id)
        job.status = BackgroundJob.STATUS_SUCCESS
        job.save(update_fields=['status'])

        retry = self.client.post(self.url, **headers)
        self.assertEqual(retry.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(retry.data, first.data)
        job.refresh_from_db()
        self.assertEqual(job.status, BackgroundJob.STATUS_SUCCESS)
        self.assertEqual(BackgroundJob.objects.filter(project_uuid='project-a', request_id=request_id).count(), 1)
        with self.assertRaises(IntegrityError), transaction.atomic(using=job._state.db):
            BackgroundJob.objects.create(project_uuid='project-a', request_id=request_id, job_type=job.job_type)

        ProjectUser.objects.filter(username=self.user.username).update(project_uuid='project-b')
        other_project = self.client.post(self.url, **headers)
        self.assertEqual(other_project.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(other_project.data, first.data)
        self.assertEqual(BackgroundJob.objects.filter(request_id=request_id).count(), 2)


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

    def test_uses_the_project_check_in_grace_period(self):
        Project.objects.filter(pk=self.project.pk).update(check_in_grace_minutes=360)

        rejected = self.create_guest('2026-12-14 07:59', '2026-12-14 15:00')
        self.assertEqual(rejected.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(rejected.data['msg'], 'Check-in cannot be more than 360 minutes before the request time.')

        accepted = self.create_guest('2026-12-14 08:00', '2026-12-14 15:00')
        self.assertEqual(accepted.status_code, status.HTTP_201_CREATED, accepted.data)

    def test_disabling_the_check_in_limit_preserves_checkout_validation(self):
        Project.objects.filter(pk=self.project.pk).update(check_in_grace_minutes=-1)

        created = self.create_guest('2026-12-12 08:00', '2026-12-14 15:00')
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        guest = Guest.objects.get(UUID=created.data['UUID'])

        updated = self.update_guest(guest, check_in='2026-12-11 08:00')
        self.assertEqual(updated.status_code, status.HTTP_200_OK, updated.data)
        guest.refresh_from_db()
        self.assertEqual(guest.check_in, datetime(2026, 12, 11, 8, tzinfo=timezone.utc))

        rejected = self.update_guest(guest, check_out='2026-12-14 14:00')
        self.assertEqual(rejected.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(rejected.data['msg'], 'Check-out must be after the request time.')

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
