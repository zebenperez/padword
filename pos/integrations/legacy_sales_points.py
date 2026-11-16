"""One-way import adapter for legacy contents.PointOfSale records."""
from django.db import transaction

from contents.models import PointOfSale

from pos.models import Catalog, ReceiptProfile, SalesPoint


@transaction.atomic
def import_legacy_sales_points(project_uuid):
    """Import legacy sales points for a project without changing the source."""
    default_catalog = Catalog.objects.filter(
        project_uuid=project_uuid, active=True
    ).order_by("id").first()
    created_count = 0
    updated_count = 0

    for legacy in PointOfSale.objects.filter(project_uuid=project_uuid).order_by("order", "id"):
        source_uuid = legacy.uuid or ""
        point = SalesPoint.objects.filter(
            project_uuid=project_uuid, source_uuid=source_uuid
        ).first() if source_uuid else None
        if point is None and legacy.ext_code:
            point = SalesPoint.objects.filter(
                project_uuid=project_uuid, source_uuid="", code=legacy.ext_code
            ).first()

        code = legacy.ext_code or ""
        conflicting_code = SalesPoint.objects.filter(
            project_uuid=project_uuid, code=code
        )
        if point is not None:
            conflicting_code = conflicting_code.exclude(pk=point.pk)
        if code and conflicting_code.exists():
            # Legacy data can reuse external codes.  The V2 constraint keeps
            # these unique, so retain the code on the first point only.
            code = ""

        values = {
            "catalog": default_catalog,
            "name": legacy.name or "Punto de venta",
            "code": code,
            "position": max(legacy.order or 0, 0),
            "active": True,
            "allow_partial_sends": legacy.partial,
            "allow_free_items": legacy.show_free,
            # The legacy switch controls room scanning, the closest initial V2
            # capability until room charging gets its own payment adapter.
            "allow_room_charge": legacy.scan_room,
        }
        if point is None:
            point = SalesPoint.objects.create(
                project_uuid=project_uuid, source_uuid=source_uuid, **values
            )
            created_count += 1
        else:
            for field, value in values.items():
                setattr(point, field, value)
            if source_uuid:
                point.source_uuid = source_uuid
            point.save()
            updated_count += 1

        ReceiptProfile.objects.update_or_create(
            sales_point=point,
            defaults={"header": legacy.ticket_head or "", "footer": legacy.ticket_footer or ""},
        )

    return {"created": created_count, "updated": updated_count}
