"""One-way migration adapter for legacy contents.Table records."""
from django.db import transaction

from contents.models import Table

from pos.models import ServiceTable


@transaction.atomic
def import_legacy_tables(sales_point):
    """Import tables linked to the legacy POS represented by ``sales_point``."""
    if not sales_point.source_uuid:
        return {"created": 0, "updated": 0, "available": False}

    created_count = 0
    updated_count = 0
    tables = Table.objects.filter(point_of_sale__uuid=sales_point.source_uuid).order_by("order", "id")
    for legacy in tables:
        source_uuid = legacy.uuid or ""
        table = ServiceTable.objects.filter(
            sales_point=sales_point, source_uuid=source_uuid
        ).first() if source_uuid else None
        values = {
            "name": legacy.name or "Mesa",
            "position": max(legacy.order or 0, 0),
            "active": True,
        }
        if table is None:
            table = ServiceTable.objects.create(
                sales_point=sales_point, source_uuid=source_uuid, **values
            )
            created_count += 1
        else:
            for field, value in values.items():
                setattr(table, field, value)
            table.save()
            updated_count += 1
    return {"created": created_count, "updated": updated_count, "available": True}
