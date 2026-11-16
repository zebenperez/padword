"""One-way migration adapter for the legacy Contents catalog."""
import json
from decimal import Decimal, InvalidOperation

from django.db import transaction

from contents.models import Category, ItemInCat

from pos.models import Product, ProductCategory


def _legacy_text(value):
    """Extract Spanish text from legacy JSON fields, preserving plain text."""
    if not value:
        return ""
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return str(value)
    if isinstance(parsed, dict):
        return str(parsed.get("ES") or parsed.get("es") or next(iter(parsed.values()), ""))
    return str(parsed)


def _legacy_price(value):
    try:
        return Decimal(str(value or "0").replace(",", "."))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


@transaction.atomic
def import_contents_catalog(catalog):
    """Import Contents for a catalog; repeats update instead of duplicating."""
    categories = list(
        Category.objects.filter(project_uuid=catalog.project_uuid).order_by("position", "id")
    )
    category_by_source = {}
    categories_created = 0
    for legacy_category in categories:
        category, created = ProductCategory.objects.update_or_create(
            catalog=catalog,
            source_uuid=legacy_category.uuid,
            defaults={
                "name": _legacy_text(legacy_category.name),
                "description": _legacy_text(legacy_category.description),
                "position": max(legacy_category.position, 0),
                "active": legacy_category.is_active == 1,
            },
        )
        category_by_source[legacy_category.uuid] = category
        categories_created += int(created)

    for legacy_category in categories:
        category = category_by_source[legacy_category.uuid]
        parent = category_by_source.get(legacy_category.parent_id)
        if category.parent_id != (parent.id if parent else None):
            category.parent = parent
            category.save(update_fields=("parent",))

    products_created = 0
    seen_item_uuids = set()
    links = (
        ItemInCat.objects.filter(category__project_uuid=catalog.project_uuid)
        .select_related("category", "item")
        .order_by("category__position", "position", "id")
    )
    for link in links:
        if link.item_id is None or link.category_id not in category_by_source:
            continue
        item = link.item
        # Item.category in the legacy system also returns the first relation.
        if item.uuid in seen_item_uuids:
            continue
        seen_item_uuids.add(item.uuid)
        _, created = Product.objects.update_or_create(
            catalog=catalog,
            source_uuid=item.uuid,
            defaults={
                "category": category_by_source[link.category_id],
                "sku": item.uuid,
                "external_code": str(item.ext_id) if item.ext_id else "",
                "name": _legacy_text(item.name),
                "description": _legacy_text(item.description),
                "price": _legacy_price(item.price),
                "position": max(link.position, 0),
                "favorite": item.favorite,
                "active": item.is_active == 1,
            },
        )
        products_created += int(created)

    return {
        "categories_created": categories_created,
        "categories_updated": len(categories) - categories_created,
        "products_created": products_created,
        "products_updated": len(seen_item_uuids) - products_created,
    }
