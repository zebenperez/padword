from decimal import Decimal

from django.db import transaction
from django.db.models import Max

from pos.models import (
    CashMovement, DailyCash, Order, OrderLine, OrderPayment, PaymentMethod,
    Product, SalesPoint, ServiceTable,
)


def get_or_open_order(*, sales_point, service_table=None, opened_by=""):
    """Return the point/table's open order, creating it when needed."""
    if not isinstance(sales_point, SalesPoint):
        raise ValueError("sales_point must be a SalesPoint")
    if service_table is not None:
        if not isinstance(service_table, ServiceTable) or service_table.sales_point_id != sales_point.id:
            raise ValueError("service_table must belong to the sales point")
    elif sales_point.uses_tables:
        raise ValueError("a table is required for this sales point")

    with transaction.atomic():
        order = Order.objects.select_for_update().filter(
            sales_point=sales_point,
            service_table=service_table,
            status=Order.Status.OPEN,
        ).first()
        if order is not None:
            return order, False
        currency = sales_point.catalog.currency if sales_point.catalog_id else "EUR"
        return Order.objects.create(
            project_uuid=sales_point.project_uuid,
            sales_point=sales_point,
            service_table=service_table,
            currency=currency,
            opened_by=opened_by,
        ), True


def add_product(*, order, product, quantity=Decimal("1"), comments=""):
    """Add a product to an open order, preserving commercial values as a snapshot."""
    if not isinstance(order, Order) or order.status != Order.Status.OPEN:
        raise ValueError("products can only be added to an open order")
    if not isinstance(product, Product) or not product.active:
        raise ValueError("product must be active")
    if order.sales_point.catalog_id != product.catalog_id:
        raise ValueError("product does not belong to the sales point catalog")
    quantity = Decimal(str(quantity))
    if quantity <= 0:
        raise ValueError("quantity must be greater than zero")

    with transaction.atomic():
        existing = OrderLine.objects.select_for_update().filter(
            order=order, product=product, comments=comments, discount_percent=0
        ).first()
        if existing is not None:
            existing.quantity += quantity
            existing.save(update_fields=("quantity", "updated_at"))
            return existing

        position = (OrderLine.objects.filter(order=order).aggregate(Max("position"))["position__max"] or 0) + 1
        return OrderLine.objects.create(
            order=order,
            product=product,
            product_name=product.name,
            product_code=product.external_code or product.sku,
            category_name=product.category.name if product.category_id else "",
            unit_price=product.price,
            tax_rate=product.tax_rate,
            quantity=quantity,
            comments=comments,
            position=position,
        )


def remove_line(*, order, line):
    if line.order_id != order.id:
        raise ValueError("line does not belong to this order")
    if order.status != Order.Status.OPEN:
        raise ValueError("lines can only be removed from an open order")
    line.delete()


def ensure_default_payment_methods(sales_point):
    """Bootstrap POS-owned methods for a new sales point, idempotently."""
    defaults = (
        ("cash", "Efectivo", PaymentMethod.Kind.CASH, 10),
        ("card", "Tarjeta", PaymentMethod.Kind.CARD, 20),
    )
    for code, name, kind, position in defaults:
        PaymentMethod.objects.get_or_create(
            sales_point=sales_point,
            code=code,
            defaults={"name": name, "kind": kind, "position": position, "active": True},
        )
    return sales_point.payment_methods.filter(active=True)


def record_payment(*, order, payment_method, amount, daily_cash, received_by=""):
    """Apply a payment and close the order atomically once fully paid."""
    amount = Decimal(str(amount))
    if not isinstance(payment_method, PaymentMethod) or payment_method.sales_point_id != order.sales_point_id:
        raise ValueError("payment method does not belong to the sales point")
    if not payment_method.active:
        raise ValueError("payment method is not active")
    if not isinstance(daily_cash, DailyCash) or daily_cash.sales_point_id != order.sales_point_id:
        raise ValueError("daily cash does not belong to the sales point")
    if not daily_cash.is_opened:
        raise ValueError("daily cash must be opened before collecting payments")
    if amount <= 0:
        raise ValueError("payment amount must be greater than zero")

    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        if locked_order.status != Order.Status.OPEN:
            raise ValueError("only open orders can receive payments")
        if amount > locked_order.balance:
            raise ValueError("payment amount exceeds the outstanding balance")

        payment = OrderPayment.objects.create(
            order=locked_order,
            payment_method=payment_method,
            method_name=payment_method.name,
            method_kind=payment_method.kind,
            amount=amount,
            received_by=received_by,
        )
        if payment_method.kind == PaymentMethod.Kind.CASH:
            CashMovement.objects.create(
                daily_cash=daily_cash,
                payment=payment,
                kind=CashMovement.Kind.SALE,
                amount=amount,
            )

        if locked_order.balance == Decimal("0.00"):
            receipt_number = (
                Order.objects.filter(sales_point=locked_order.sales_point)
                .aggregate(Max("receipt_number"))["receipt_number__max"] or 0
            ) + 1
            locked_order.status = Order.Status.PAID
            locked_order.receipt_number = receipt_number
            locked_order.paid_by = received_by
            from django.utils import timezone
            locked_order.paid_at = timezone.now()
            locked_order.save(update_fields=(
                "status", "receipt_number", "paid_by", "paid_at", "updated_at",
            ))
        return payment, locked_order
