import uuid
from datetime import time

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from web.models import Project, ProjectUser

from .forms import VehiclePlateForm
from .models import PlateType, VehiclePlate
from .views import _plate_type_color


class PlateTypeColorTests(SimpleTestCase):
    def test_schedule_in_display_name_preserves_reference_color(self):
        types = (
            ("01", "Permanente (24h)", "permanente"),
            ("02", "Diario (De 8h a 24h)", "diario"),
            ("03", "Mañana (8h - 16h)", "manana"),
            ("04", "Tarde (16h - 24h)", "tarde"),
            ("05", "Nocturno (24h - 8h)", "nocturno"),
            ("03", "Visitantes (8h - 16h)", "other"),
        )
        for code, name, color in types:
            with self.subTest(name=name):
                self.assertEqual(_plate_type_color(PlateType(name=name, code=code)), color)


class PlateTypeAvailabilityTests(TestCase):
    def setUp(self):
        self.project = Project.objects.create(
            uuid=str(uuid.uuid4()), name="Proyecto A"
        )
        self.other_project = Project.objects.create(
            uuid=str(uuid.uuid4()), name="Proyecto B"
        )

    def test_vehicle_plate_form_includes_global_and_project_types_only(self):
        global_type = PlateType.objects.create(name="Global")
        project_type = PlateType.objects.create(
            name="Solo A", project=self.project
        )
        other_project_type = PlateType.objects.create(
            name="Solo B", project=self.other_project
        )

        form = VehiclePlateForm(project=self.project)

        self.assertSetEqual(
            set(form.fields["plate_type"].queryset),
            {global_type, project_type},
        )
        self.assertNotIn(other_project_type, form.fields["plate_type"].queryset)

    def test_vehicle_plate_rejects_a_type_from_another_project(self):
        other_project_type = PlateType.objects.create(
            name="Solo B", project=self.other_project
        )
        vehicle_plate = VehiclePlate(
            plate="1234 ABC",
            plate_normalized="1234ABC",
            plate_type=other_project_type,
            project=self.project,
        )

        with self.assertRaises(ValidationError):
            vehicle_plate.full_clean()


class PlateTypeManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.project = Project.objects.create(uuid=str(uuid.uuid4()), name="Proyecto")
        cls.admin = User.objects.create_user(username="plate-admin")
        cls.admin.groups.add(Group.objects.create(name="admins"))
        cls.operator = User.objects.create_user(username="plate-operator")
        cls.operator.groups.add(Group.objects.create(name="projects"))
        ProjectUser.objects.create(username=cls.operator.username, project_uuid=cls.project.uuid)
        cls.supervisor = User.objects.create_user(username="plate-supervisor")
        cls.supervisor.groups.add(Group.objects.create(name="project_manager_admin"))
        cls.superuser = User.objects.create_user(username="plate-superuser", is_superuser=True)

    def setUp(self):
        self.details_url = reverse("project-details", args=[self.project.pk, "plate-types"])
        self.manage_url = reverse("project-plate-type-manage")
        self.create_data = {"project_id": self.project.pk, "action": "create", "name": "Diario"}

    def test_admin_can_create_a_type_from_the_project_tab(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.details_url), 'id="plate-types"')

        response = self.client.post(self.manage_url, self.create_data)

        self.assertRedirects(response, self.details_url, fetch_redirect_response=False)
        self.assertTrue(PlateType.objects.filter(project=self.project, name="Diario").exists())

    def test_other_roles_cannot_create_project_types(self):
        for user, status_code in ((self.operator, 302), (self.supervisor, 403), (self.superuser, 403)):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.post(self.manage_url, self.create_data).status_code, status_code)

        self.assertFalse(PlateType.objects.filter(project=self.project).exists())
        self.assertNotContains(self.client.get(self.details_url), 'id="plate-types"')

    def test_vehicle_access_does_not_expose_type_management(self):
        self.client.force_login(self.operator)
        plate_list_url = reverse("vehicle_access:vehicle-plates")
        self.assertNotContains(self.client.get(plate_list_url), "Tipos de matrícula")
        self.assertIn(self.client.post(f"{plate_list_url}types/", self.create_data).status_code, (404, 405))

        self.client.force_login(self.admin)
        admin_list_url = reverse("vehicle_access:admin-vehicle-plates", args=[self.project.uuid])
        self.assertNotContains(self.client.get(admin_list_url), "Tipos de matrícula")
        self.assertEqual(self.client.post(f"{admin_list_url}types/", self.create_data).status_code, 404)
        self.assertFalse(PlateType.objects.filter(project=self.project).exists())


class VehiclePlatePaginationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.project = Project.objects.create(uuid=str(uuid.uuid4()), name="Proyecto")
        other = Project.objects.create(uuid=str(uuid.uuid4()), name="Otro proyecto")
        cls.user = User.objects.create_user(username="plate-operator")
        cls.user.groups.add(Group.objects.create(name="projects"))
        ProjectUser.objects.create(username=cls.user.username, project_uuid=cls.project.uuid)
        cls.plate_type = PlateType.objects.create(name="Diario", project=cls.project)
        permanent = PlateType.objects.create(name="Permanente")
        for index in range(31):
            VehiclePlate.objects.create(
                project=cls.project,
                plate=f"TEST {index:03d}",
                plate_type=cls.plate_type if index % 2 == 0 else permanent,
            )
        VehiclePlate.objects.create(project=other, plate="TEST 100", plate_type=permanent)

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("vehicle_access:vehicle-plates")

    def test_page_sizes_and_project_scope(self):
        for size in (10, 25, 50):
            with self.subTest(size=size):
                response = self.client.get(self.url, {"rows": size})
                page = response.context["items"]
                self.assertEqual(len(page), min(size, 31))
                self.assertEqual(page.paginator.count, 31)
        response = self.client.get(self.url, {"rows": 200, "page": 2})
        self.assertEqual(response.context["items"][0].plate, "TEST 010")
        self.assertEqual(len(response.context["items"]), 10)

    def test_search_and_type_filter_apply_before_pagination(self):
        response = self.client.get(
            self.url, {"q": "test-0", "type": self.plate_type.pk, "page": 2}
        )
        self.assertEqual(response.context["items"].paginator.count, 16)
        self.assertEqual(
            [plate.plate for plate in response.context["items"]],
            ["TEST 020", "TEST 022", "TEST 024", "TEST 026", "TEST 028", "TEST 030"],
        )
        self.assertEqual(response.context["search_total"], 31)

    def test_removing_last_result_on_a_page_keeps_filters(self):
        plate = VehiclePlate.objects.get(project=self.project, plate="TEST 000")
        remove_url = reverse("vehicle_access:vehicle-plate-remove", args=[plate.pk])
        response = self.client.post(f"{remove_url}?q=test&rows=10&sort=-plate&page=4", follow=True)
        self.assertEqual(response.context["items"].number, 3)
        self.assertEqual(response.context["items"].paginator.count, 30)
        self.assertEqual(response.context["search_query"], "test")
        self.assertEqual(response.context["sort"], "-plate")

    def test_descending_plate_order_applies_before_pagination(self):
        response = self.client.get(
            self.url, {"q": "test-0", "type": self.plate_type.pk, "sort": "-plate", "page": 2}
        )
        self.assertEqual(
            [plate.plate for plate in response.context["items"]],
            ["TEST 010", "TEST 008", "TEST 006", "TEST 004", "TEST 002", "TEST 000"],
        )
        self.assertContains(response, 'aria-sort="descending"')

    def test_type_order_uses_the_display_name(self):
        earlier_type = PlateType.objects.create(name="Abierto", project=self.project)
        VehiclePlate.objects.create(
            project=self.project, plate="TEST 090", plate_type=earlier_type,
        )
        for sort, first_plate in (("type", "TEST 090"), ("-type", "TEST 029")):
            with self.subTest(sort=sort):
                response = self.client.get(self.url, {"sort": sort})
                self.assertEqual(response.context["items"][0].plate, first_plate)

    def test_time_order_uses_start_then_end_and_puts_missing_hours_last(self):
        self.plate_type.ini_hour = time(8)
        self.plate_type.end_hour = time(16)
        self.plate_type.save()
        short_shift = PlateType.objects.create(
            project=self.project, name="Corto", ini_hour=time(8), end_hour=time(12),
        )
        VehiclePlate.objects.create(project=self.project, plate="TEST 090", plate_type=short_shift)
        for sort, first_plate in (("hours", "TEST 090"), ("-hours", "TEST 030")):
            with self.subTest(sort=sort):
                response = self.client.get(self.url, {"sort": sort, "rows": 50})
                self.assertEqual(response.context["items"][0].plate, first_plate)
                self.assertIsNone(response.context["items"][-1].plate_type.ini_hour)

    def test_new_plate_is_shown_on_its_sorted_page(self):
        self.plate_type.ini_hour = time(8)
        self.plate_type.save()
        permanent = PlateType.objects.get(name="Permanente")
        response = self.client.post(
            f"{self.url}?sort=-hours",
            {"plate": "TEST 000A", "plate_type": permanent.pk},
            follow=True,
        )
        self.assertEqual(response.context["sort"], "-hours")
        self.assertEqual(response.context["items"].number, 4)
        self.assertEqual(response.context["items"][-1].plate, "TEST 000A")
