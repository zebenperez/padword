from django.urls import path

from . import views

app_name = "pos"

urlpatterns = [
    path("", views.catalog_list, name="catalog-list"),
    path("access/<slug:project_uuid>/", views.tpv_access, name="tpv-access"),
    path("access/<slug:project_uuid>/login/", views.tpv_login_form, name="tpv-login-form"),
    path("access/<slug:project_uuid>/login/submit/", views.tpv_login, name="tpv-login"),
    path("access/<slug:project_uuid>/logout/", views.tpv_logout, name="tpv-logout"),
    path("access/<slug:project_uuid>/sales-points/", views.tpv_sales_points, name="tpv-sales-points"),
    path(
        "access/<slug:project_uuid>/sales-points/<uuid:sales_point_uuid>/cash-opening/",
        views.tpv_cash_opening,
        name="tpv-cash-opening",
    ),
    path(
        "access/<slug:project_uuid>/sales-points/<uuid:sales_point_uuid>/tables/",
        views.tpv_tables,
        name="tpv-tables",
    ),
    path(
        "access/<slug:project_uuid>/sales-points/<uuid:sales_point_uuid>/open-order/",
        views.tpv_open_order,
        name="tpv-open-order",
    ),
    path(
        "access/<slug:project_uuid>/orders/<uuid:order_uuid>/",
        views.tpv_order,
        name="tpv-order",
    ),
    path(
        "access/<slug:project_uuid>/orders/<uuid:order_uuid>/checkout/",
        views.tpv_checkout,
        name="tpv-checkout",
    ),
    path(
        "access/<slug:project_uuid>/orders/<uuid:order_uuid>/receipt/",
        views.tpv_receipt,
        name="tpv-receipt",
    ),
    path(
        "access/<slug:project_uuid>/orders/<uuid:order_uuid>/products/<uuid:product_uuid>/add/",
        views.tpv_add_product,
        name="tpv-add-product",
    ),
    path(
        "access/<slug:project_uuid>/orders/<uuid:order_uuid>/lines/<int:line_id>/remove/",
        views.tpv_remove_line,
        name="tpv-remove-line",
    ),
    path(
        "projects/<slug:project_uuid>/catalog/",
        views.project_catalog,
        name="project-catalog",
    ),
    path(
        "projects/<slug:project_uuid>/sales-points/",
        views.project_sales_points,
        name="project-sales-points",
    ),
    path("projects/<slug:project_uuid>/tickets/", views.project_tickets, name="project-tickets"),
    path(
        "projects/<slug:project_uuid>/tickets/<uuid:order_uuid>/",
        views.project_ticket_detail,
        name="project-ticket-detail",
    ),
    path(
        "projects/<slug:project_uuid>/tickets/<uuid:order_uuid>/print/",
        views.project_ticket_print,
        name="project-ticket-print",
    ),
    path(
        "projects/<slug:project_uuid>/sales-points/<uuid:sales_point_uuid>/delete/",
        views.sales_point_delete,
        name="sales-point-delete",
    ),
    path(
        "projects/<slug:project_uuid>/sales-points/import-legacy/",
        views.project_sales_points_import,
        name="project-sales-points-import",
    ),
    path(
        "projects/<slug:project_uuid>/sales-points/<uuid:sales_point_uuid>/tables/",
        views.service_tables,
        name="service-tables",
    ),
    path(
        "projects/<slug:project_uuid>/sales-points/<uuid:sales_point_uuid>/tables/import-legacy/",
        views.service_tables_import,
        name="service-tables-import",
    ),
    path(
        "projects/<slug:project_uuid>/sales-points/<uuid:sales_point_uuid>/tables/<uuid:table_uuid>/delete/",
        views.service_table_delete,
        name="service-table-delete",
    ),
    path("catalogs/<uuid:catalog_uuid>/", views.catalog_detail, name="catalog-detail"),
    path(
        "catalogs/<uuid:catalog_uuid>/import-contents/",
        views.catalog_import_contents,
        name="catalog-import-contents",
    ),
    path(
        "catalogs/<uuid:catalog_uuid>/products/<uuid:product_uuid>/delete/",
        views.product_delete,
        name="product-delete",
    ),
    path(
        "catalogs/<uuid:catalog_uuid>/categories/<uuid:category_uuid>/delete/",
        views.category_delete,
        name="category-delete",
    ),
]
