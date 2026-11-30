import re
import uuid

from django.db import models
from django.db.models import Q
from django.core.exceptions import ValidationError
from django.utils.translation import ugettext_lazy as _


def normalize_plate(value):
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


class PlateTypeQuerySet(models.QuerySet):
    def available_for_project(self, project):
        """Return types that are global or belong to the requested project."""
        return self.filter(Q(project=project) | Q(project__isnull=True))


class PlateType(models.Model):
    objects = PlateTypeQuerySet.as_manager()

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    project = models.ForeignKey(
        "web.Project",
        verbose_name=_("Proyecto"),
        to_field="uuid",
        db_column="project_uuid",
        on_delete=models.CASCADE,
        related_name="plate_types",
        null=True,
        blank=True,
        help_text=_("Déjalo vacío para que el tipo esté disponible en todos los proyectos."),
    )
    name = models.CharField(_("Nombre"), max_length=100)
    code = models.CharField(
        _("Código"), max_length=50, null=True, blank=True
    )
    ini_hour = models.TimeField(_("Hora de inicio"), null=True, blank=True)
    end_hour = models.TimeField(_("Hora de fin"), null=True, blank=True)

    class Meta:
        verbose_name = _("Tipo de matrícula")
        verbose_name_plural = _("Tipos de matrícula")
        ordering = ["code", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "name"], name="vehicle_access_plate_type_name_project"
            ),
            models.UniqueConstraint(
                fields=["project", "code"], name="vehicle_access_plate_type_code_project"
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        for field in ("name", "code"):
            value = getattr(self, field)
            if value in (None, ""):
                continue

            queryset = PlateType.objects.filter(**{field: value}).exclude(pk=self.pk)
            if self.project_id:
                queryset = queryset.filter(
                    Q(project_id=self.project_id) | Q(project__isnull=True)
                )

            if queryset.exists():
                scope = "el proyecto o global" if self.project_id else "otro tipo"
                raise ValidationError({
                    field: "Ya existe un tipo con este valor en {}.".format(scope)
                })


class VehiclePlate(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    plate = models.CharField(_("Matrícula"), max_length=20)
    plate_normalized = models.CharField(
        _("Matrícula normalizada"), max_length=20, editable=False
    )
    plate_type = models.ForeignKey(
        PlateType,
        verbose_name=_("Tipo de matrícula"),
        on_delete=models.PROTECT,
        related_name="vehicle_plates",
    )
    project = models.ForeignKey(
        "web.Project",
        verbose_name=_("Proyecto"),
        to_field="uuid",
        db_column="project_uuid",
        on_delete=models.CASCADE,
        related_name="vehicle_plates",
    )

    class Meta:
        verbose_name = _("Matrícula de vehículo")
        verbose_name_plural = _("Matrículas de vehículos")
        ordering = ["project", "plate_normalized"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "plate_normalized"],
                name="vehicle_access_unique_plate_project",
            )
        ]

    def __str__(self):
        return self.plate

    def clean(self):
        super().clean()
        if (
            self.project_id
            and self.plate_type_id
            and self.plate_type.project_id not in (None, self.project_id)
        ):
            raise ValidationError({
                "plate_type": "El tipo de matrícula pertenece a otro proyecto."
            })

    def save(self, *args, **kwargs):
        self.plate_normalized = normalize_plate(self.plate)
        super().save(*args, **kwargs)
