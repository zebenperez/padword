import uuid
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import ugettext_lazy as _


class Catalog(models.Model):
    """A POS-owned catalog scoped by an external tenant/project identifier."""

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    project_uuid = models.CharField(_("UUID del proyecto"), max_length=36, db_index=True)
    name = models.CharField(_("Nombre"), max_length=150)
    currency = models.CharField(_("Moneda"), max_length=3, default="EUR")
    active = models.BooleanField(_("Activo"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Catálogo TPV")
        verbose_name_plural = _("Catálogos TPV")
        ordering = ("project_uuid", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("project_uuid", "name"), name="pos_catalog_unique_project_name"
            )
        ]

    def __str__(self):
        return "{} · {}".format(self.project_uuid, self.name)


class ProductCategory(models.Model):
    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    catalog = models.ForeignKey(Catalog, on_delete=models.CASCADE, related_name="categories")
    source_uuid = models.CharField(max_length=36, blank=True, db_index=True, editable=False)
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="children"
    )
    name = models.CharField(_("Nombre"), max_length=150)
    description = models.TextField(_("Descripción"), blank=True)
    position = models.PositiveIntegerField(_("Orden"), default=0)
    active = models.BooleanField(_("Activa"), default=True)

    class Meta:
        verbose_name = _("Familia TPV")
        verbose_name_plural = _("Familias TPV")
        ordering = ("position", "name")
        indexes = [
            models.Index(fields=("catalog",), name="pos_category_catalog_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("catalog", "parent", "name"),
                condition=models.Q(source_uuid=""),
                name="pos_category_unique_manual_catalog_parent_name",
            ),
            models.UniqueConstraint(
                fields=("catalog", "source_uuid"),
                condition=~models.Q(source_uuid=""),
                name="pos_category_unique_catalog_source",
            ),
        ]

    def clean(self):
        if self.parent_id and self.parent.catalog_id != self.catalog_id:
            raise ValidationError({"parent": _("La familia padre debe pertenecer al mismo catálogo.")})
        parent = self.parent
        visited = {self.pk}
        while parent is not None:
            if parent.pk in visited:
                raise ValidationError({"parent": _("Una familia no puede ser su propia antecesora.")})
            visited.add(parent.pk)
            parent = parent.parent

    def __str__(self):
        return self.name


class Product(models.Model):
    """A sellable catalog item. Sale lines will snapshot these values in a later phase."""

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    catalog = models.ForeignKey(Catalog, on_delete=models.CASCADE, related_name="products")
    source_uuid = models.CharField(max_length=36, blank=True, db_index=True, editable=False)
    category = models.ForeignKey(
        ProductCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
        verbose_name=_("Familia"),
    )
    sku = models.CharField(_("Referencia"), max_length=80, blank=True)
    external_code = models.CharField(_("Código externo"), max_length=100, blank=True)
    name = models.CharField(_("Nombre"), max_length=200)
    description = models.TextField(_("Descripción"), blank=True)
    price = models.DecimalField(_("Precio"), max_digits=12, decimal_places=2)
    tax_rate = models.DecimalField(_("IVA (%)"), max_digits=5, decimal_places=2, default=0)
    position = models.PositiveIntegerField(_("Orden"), default=0)
    favorite = models.BooleanField(_("Favorito"), default=False)
    active = models.BooleanField(_("Activo"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Producto TPV")
        verbose_name_plural = _("Productos TPV")
        ordering = ("position", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("catalog", "sku"),
                condition=~models.Q(sku=""),
                name="pos_product_unique_catalog_sku",
            ),
            models.UniqueConstraint(
                fields=("catalog", "source_uuid"),
                condition=~models.Q(source_uuid=""),
                name="pos_product_unique_catalog_source",
            ),
        ]

    def clean(self):
        if self.category_id and self.category.catalog_id != self.catalog_id:
            raise ValidationError({"category": _("La familia debe pertenecer al mismo catálogo.")})

    def __str__(self):
        return self.name


class SalesPoint(models.Model):
    """A V2 operating sales point, independent from contents.PointOfSale."""

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    project_uuid = models.CharField(_("UUID del proyecto"), max_length=36, db_index=True)
    source_uuid = models.CharField(max_length=255, blank=True, db_index=True, editable=False)
    catalog = models.ForeignKey(
        Catalog,
        verbose_name=_("Catálogo"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sales_points",
    )
    name = models.CharField(_("Nombre"), max_length=150)
    code = models.CharField(_("Código"), max_length=50, blank=True)
    position = models.PositiveIntegerField(_("Orden"), default=0)
    active = models.BooleanField(_("Activo"), default=True)
    allow_partial_sends = models.BooleanField(_("Permitir envíos parciales"), default=False)
    allow_free_items = models.BooleanField(_("Permitir invitaciones"), default=True)
    allow_room_charge = models.BooleanField(_("Permitir cargo a habitación"), default=True)
    uses_tables = models.BooleanField(_("Usa mesas"), default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Punto de venta POS")
        verbose_name_plural = _("Puntos de venta POS")
        ordering = ("position", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("project_uuid", "code"),
                condition=~models.Q(code=""),
                name="pos_sales_point_unique_project_code",
            ),
            models.UniqueConstraint(
                fields=("project_uuid", "source_uuid"),
                condition=~models.Q(source_uuid=""),
                name="pos_sales_point_unique_project_source",
            ),
        ]

    def clean(self):
        if self.catalog_id and self.catalog.project_uuid != self.project_uuid:
            raise ValidationError({"catalog": _("El catálogo debe pertenecer al mismo proyecto.")})

    def __str__(self):
        return self.name


class DailyCash(models.Model):
    """One cash drawer per sales point and local business day.

    ``opening_amount=None`` deliberately means that the drawer exists but has
    not been opened by an operator yet; zero is therefore a valid fund.
    """

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    sales_point = models.ForeignKey(
        SalesPoint, on_delete=models.PROTECT, related_name="daily_cashes",
        verbose_name=_("Punto de venta"),
    )
    business_date = models.DateField(_("Fecha de caja"), db_index=True)
    opening_amount = models.DecimalField(
        _("Fondo de caja"), max_digits=12, decimal_places=2, null=True, blank=True
    )
    opened_by = models.CharField(_("Abierta por"), max_length=150, blank=True)
    opened_at = models.DateTimeField(_("Fecha de apertura"), null=True, blank=True)
    closed_at = models.DateTimeField(_("Fecha de cierre"), null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Caja diaria POS")
        verbose_name_plural = _("Cajas diarias POS")
        ordering = ("-business_date", "sales_point")
        constraints = [
            models.UniqueConstraint(
                fields=("sales_point", "business_date"),
                name="pos_daily_cash_unique_sales_point_date",
            ),
        ]

    @property
    def is_opened(self):
        return self.opening_amount is not None

    def __str__(self):
        return "{} · {}".format(self.sales_point, self.business_date)


class PaymentMethod(models.Model):
    """A POS-owned payment option, scoped to one sales point."""

    class Kind(models.TextChoices):
        CASH = "cash", _("Efectivo")
        CARD = "card", _("Tarjeta")
        ROOM = "room", _("Cargo a habitación")
        FREE = "free", _("Invitación")

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    sales_point = models.ForeignKey(
        SalesPoint, on_delete=models.CASCADE, related_name="payment_methods",
        verbose_name=_("Punto de venta"),
    )
    code = models.CharField(_("Código"), max_length=40)
    name = models.CharField(_("Nombre"), max_length=100)
    kind = models.CharField(_("Tipo"), max_length=20, choices=Kind.choices)
    position = models.PositiveIntegerField(_("Orden"), default=0)
    active = models.BooleanField(_("Activo"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Método de pago POS")
        verbose_name_plural = _("Métodos de pago POS")
        ordering = ("position", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("sales_point", "code"), name="pos_payment_method_unique_sales_point_code"
            ),
        ]

    def __str__(self):
        return self.name


class ServiceTable(models.Model):
    """A POS V2 service table; live totals come from future sales, not this model."""

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    source_uuid = models.CharField(max_length=255, blank=True, db_index=True, editable=False)
    sales_point = models.ForeignKey(
        SalesPoint, on_delete=models.CASCADE, related_name="service_tables", verbose_name=_("Punto de venta")
    )
    name = models.CharField(_("Nombre"), max_length=200)
    code = models.CharField(_("Código"), max_length=50, blank=True)
    position = models.PositiveIntegerField(_("Orden"), default=0)
    capacity = models.PositiveIntegerField(_("Capacidad"), null=True, blank=True)
    active = models.BooleanField(_("Activa"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Mesa POS")
        verbose_name_plural = _("Mesas POS")
        ordering = ("position", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("sales_point", "source_uuid"),
                condition=~models.Q(source_uuid=""),
                name="pos_service_table_unique_source",
            ),
            models.UniqueConstraint(
                fields=("sales_point", "code"),
                condition=~models.Q(code=""),
                name="pos_service_table_unique_code",
            ),
        ]

    def __str__(self):
        return self.name


class Order(models.Model):
    """An operational POS order; a ticket or payment comes in later stages."""

    class Status(models.TextChoices):
        OPEN = "open", _("Abierta")
        SENT = "sent", _("Enviada")
        PAID = "paid", _("Cobrada")
        CANCELLED = "cancelled", _("Cancelada")

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    project_uuid = models.CharField(_("UUID del proyecto"), max_length=36, db_index=True)
    sales_point = models.ForeignKey(
        SalesPoint, on_delete=models.PROTECT, related_name="orders", verbose_name=_("Punto de venta")
    )
    service_table = models.ForeignKey(
        ServiceTable,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name=_("Mesa"),
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    currency = models.CharField(_("Moneda"), max_length=3, default="EUR")
    opened_by = models.CharField(_("Abierta por"), max_length=150, blank=True)
    receipt_number = models.PositiveIntegerField(_("Número de ticket"), null=True, blank=True)
    paid_by = models.CharField(_("Cobrada por"), max_length=150, blank=True)
    paid_at = models.DateTimeField(_("Fecha de cobro"), null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Comanda POS")
        verbose_name_plural = _("Comandas POS")
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("sales_point", "receipt_number"),
                name="pos_order_unique_sales_point_receipt_number",
            ),
        ]

    def clean(self):
        if self.sales_point_id and self.sales_point.project_uuid != self.project_uuid:
            raise ValidationError({"sales_point": _("El punto de venta debe pertenecer al proyecto.")})
        if self.service_table_id and self.service_table.sales_point_id != self.sales_point_id:
            raise ValidationError({"service_table": _("La mesa debe pertenecer al punto de venta.")})

    @property
    def total(self):
        return sum((line.total for line in self.lines.all()), Decimal("0.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    @property
    def payment_total(self):
        return sum((payment.amount for payment in self.payments.all()), Decimal("0.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    @property
    def balance(self):
        return max(Decimal("0.00"), self.total - self.payment_total).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    def __str__(self):
        return "{} · {}".format(self.sales_point, self.created_at.strftime("%Y-%m-%d %H:%M"))


class OrderLine(models.Model):
    """Immutable commercial snapshot of a product added to an Order."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines", verbose_name=_("Comanda"))
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_lines",
        verbose_name=_("Producto"),
    )
    product_name = models.CharField(_("Producto"), max_length=200)
    product_code = models.CharField(_("Código de producto"), max_length=100, blank=True)
    category_name = models.CharField(_("Familia"), max_length=150, blank=True)
    unit_price = models.DecimalField(_("Precio unitario"), max_digits=12, decimal_places=2)
    tax_rate = models.DecimalField(_("IVA (%)"), max_digits=5, decimal_places=2, default=0)
    quantity = models.DecimalField(_("Cantidad"), max_digits=8, decimal_places=3, default=1)
    discount_percent = models.DecimalField(_("Descuento (%)"), max_digits=5, decimal_places=2, default=0)
    comments = models.TextField(_("Comentarios"), blank=True)
    position = models.PositiveIntegerField(_("Orden"), default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Línea de comanda POS")
        verbose_name_plural = _("Líneas de comanda POS")
        ordering = ("position", "id")

    @property
    def total(self):
        subtotal = self.unit_price * self.quantity
        return (subtotal - (subtotal * self.discount_percent / 100)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    def __str__(self):
        return self.product_name


class OrderPayment(models.Model):
    """An immutable payment allocation against an order."""

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments", verbose_name=_("Comanda"))
    payment_method = models.ForeignKey(
        PaymentMethod, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="payments", verbose_name=_("Método de pago"),
    )
    method_name = models.CharField(_("Método de pago"), max_length=100)
    method_kind = models.CharField(_("Tipo de pago"), max_length=20)
    amount = models.DecimalField(_("Importe"), max_digits=12, decimal_places=2)
    received_by = models.CharField(_("Cobrada por"), max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Cobro POS")
        verbose_name_plural = _("Cobros POS")
        ordering = ("created_at", "id")

    def __str__(self):
        return "{} · {}".format(self.method_name, self.amount)


class CashMovement(models.Model):
    """Cash-only movement used to reconcile the POS daily drawer."""

    class Kind(models.TextChoices):
        SALE = "sale", _("Cobro de venta")

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    daily_cash = models.ForeignKey(DailyCash, on_delete=models.PROTECT, related_name="movements")
    payment = models.OneToOneField(OrderPayment, on_delete=models.CASCADE, related_name="cash_movement")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.SALE)
    amount = models.DecimalField(_("Importe"), max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("Movimiento de caja POS")
        verbose_name_plural = _("Movimientos de caja POS")
        ordering = ("created_at", "id")


class ReceiptProfile(models.Model):
    """Printable ticket copy owned by a V2 sales point."""

    sales_point = models.OneToOneField(
        SalesPoint, on_delete=models.CASCADE, related_name="receipt_profile"
    )
    header = models.TextField(_("Cabecera del ticket"), blank=True)
    footer = models.TextField(_("Pie del ticket"), blank=True)

    class Meta:
        verbose_name = _("Perfil de ticket POS")
        verbose_name_plural = _("Perfiles de ticket POS")
