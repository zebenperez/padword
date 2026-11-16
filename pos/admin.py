from django.contrib import admin

from .models import (
    CashMovement, Catalog, DailyCash, Order, OrderLine, OrderPayment, PaymentMethod,
    Product, ProductCategory, ReceiptProfile, SalesPoint, ServiceTable,
)


class ProductCategoryInline(admin.TabularInline):
    model = ProductCategory
    extra = 0


@admin.register(Catalog)
class CatalogAdmin(admin.ModelAdmin):
    list_display = ("name", "project_uuid", "currency", "active", "updated_at")
    list_filter = ("active", "currency")
    search_fields = ("name", "project_uuid")
    inlines = (ProductCategoryInline,)


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "catalog", "parent", "position", "active")
    list_filter = ("catalog", "active")
    search_fields = ("name",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "catalog", "category", "price", "tax_rate", "active")
    list_filter = ("catalog", "category", "active", "favorite")
    search_fields = ("name", "sku", "external_code")


class ReceiptProfileInline(admin.StackedInline):
    model = ReceiptProfile
    extra = 0


@admin.register(SalesPoint)
class SalesPointAdmin(admin.ModelAdmin):
    list_display = ("name", "project_uuid", "catalog", "code", "active")
    list_filter = ("active", "allow_partial_sends", "allow_free_items", "allow_room_charge")
    search_fields = ("name", "code", "project_uuid")
    inlines = (ReceiptProfileInline,)


@admin.register(ServiceTable)
class ServiceTableAdmin(admin.ModelAdmin):
    list_display = ("name", "sales_point", "position", "capacity", "active")
    list_filter = ("sales_point", "active")
    search_fields = ("name", "code", "source_uuid")


@admin.register(DailyCash)
class DailyCashAdmin(admin.ModelAdmin):
    list_display = ("sales_point", "business_date", "opening_amount", "opened_by", "opened_at", "closed_at")
    list_filter = ("sales_point", "business_date")
    search_fields = ("sales_point__name", "opened_by")


@admin.register(PaymentMethod)
class PaymentMethodAdmin(admin.ModelAdmin):
    list_display = ("name", "sales_point", "kind", "code", "active", "position")
    list_filter = ("kind", "active", "sales_point")
    search_fields = ("name", "code", "sales_point__name")


@admin.register(OrderPayment)
class OrderPaymentAdmin(admin.ModelAdmin):
    list_display = ("order", "method_name", "amount", "received_by", "created_at")
    list_filter = ("method_kind", "payment_method")
    search_fields = ("order__uuid", "received_by", "method_name")


@admin.register(CashMovement)
class CashMovementAdmin(admin.ModelAdmin):
    list_display = ("daily_cash", "kind", "amount", "payment", "created_at")
    list_filter = ("kind", "daily_cash__sales_point")
    search_fields = ("payment__order__uuid",)


class OrderLineInline(admin.TabularInline):
    model = OrderLine
    extra = 0
    readonly_fields = ("product_name", "product_code", "category_name", "unit_price", "tax_rate")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "sales_point", "service_table", "status", "opened_by", "created_at")
    list_filter = ("status", "sales_point")
    search_fields = ("uuid", "opened_by")
    inlines = (OrderLineInline,)
