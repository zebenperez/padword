from functools import wraps

from django.contrib import auth, messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Exists, OuterRef
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_date
from django.utils import timezone
from django.utils.translation import ugettext_lazy as _
from django.views.decorators.http import require_POST

from padword.decorators import group_required

from .forms import (
    CatalogForm, DailyCashOpeningForm, OrderPaymentForm, ProductCategoryForm, ProductForm, SalesPointForm,
    ServiceTableForm, ServiceTableRangeForm,
)
from .models import (
    Catalog, DailyCash, Order, OrderLine, Product, ProductCategory, ReceiptProfile, SalesPoint,
    ServiceTable,
)
from .services.orders import (
    add_product, ensure_default_payment_methods, get_or_open_order, record_payment,
    remove_line,
)


def _currency_from_project(project):
    """Translate the legacy project's free-text currency into an ISO code."""
    currency = (project.currency or "EUR").strip().upper()
    return {"€": "EUR", "EURO": "EUR", "EUROS": "EUR"}.get(
        currency, currency if len(currency) == 3 else "EUR"
    )


def _project_for_pos_management(request, project_uuid):
    """Local adapter for the external Project ownership boundary."""
    from web.models import Project

    project = get_object_or_404(Project, uuid=project_uuid)
    if not _is_pos_admin(request):
        raise PermissionDenied
    return project


def _project_for_tpv_access(request, project_uuid):
    """Return the project only when this session belongs to its waiter."""
    from web.models import Project, Waiter

    project = get_object_or_404(Project, uuid=project_uuid)
    if request.user.is_authenticated and request.user.groups.filter(name="waiters").exists() and Waiter.objects.filter(
        username=request.user.username, project_uuid=project.uuid
    ).exists():
        return project
    raise PermissionDenied


def _public_tpv_project(project_uuid):
    """Public boundary used only by the project-specific welcome and login."""
    from web.models import Project

    return get_object_or_404(Project, uuid=project_uuid, active=1)


def _is_project_waiter(request, project):
    from web.models import Waiter

    return (
        request.user.is_authenticated
        and request.user.groups.filter(name="waiters").exists()
        and Waiter.objects.filter(username=request.user.username, project_uuid=project.uuid).exists()
    )


def tpv_waiter_required(view):
    """Send TPV operators to its own project-aware login, never global login."""
    @wraps(view)
    def wrapped(request, project_uuid, *args, **kwargs):
        project = _public_tpv_project(project_uuid)
        if not _is_project_waiter(request, project):
            return redirect("pos:tpv-login-form", project_uuid=project.uuid)
        return view(request, project_uuid, *args, **kwargs)
    return wrapped


def _catalog_for_management(request, catalog_uuid):
    """Local authorization adapter for a catalog's external project owner."""
    catalog = get_object_or_404(Catalog, uuid=catalog_uuid)
    if _is_pos_admin(request):
        return catalog
    raise PermissionDenied


def _is_pos_admin(request):
    """POS catalogue configuration is currently restricted to admins only."""
    return request.user.is_superuser or request.user.groups.filter(name="admins").exists()


def _category_tree(categories):
    """Return a stable, display-ready hierarchy without recursive templates."""
    children = {}
    category_ids = {category.id for category in categories}
    for category in categories:
        parent_id = category.parent_id if category.parent_id in category_ids else None
        children.setdefault(parent_id, []).append(category)

    tree = []
    visited = set()

    def append_branch(parent_id, depth):
        for category in children.get(parent_id, []):
            if category.id in visited:
                continue
            visited.add(category.id)
            tree.append({
                "category": category,
                "depth": depth,
                "has_children": bool(children.get(category.id)),
            })
            append_branch(category.id, depth + 1)

    append_branch(None, 0)
    # A malformed legacy cycle should not make the catalog page unusable.
    for category in categories:
        if category.id not in visited:
            tree.append({
                "category": category,
                "depth": 0,
                "has_children": bool(children.get(category.id)),
            })
            append_branch(category.id, 1)
    return tree


def _category_subtree_ids(categories, root_id):
    children = {}
    for category in categories:
        children.setdefault(category.parent_id, []).append(category.id)

    result = []
    pending = [root_id]
    visited = set()
    while pending:
        category_id = pending.pop()
        if category_id in visited:
            continue
        visited.add(category_id)
        result.append(category_id)
        pending.extend(children.get(category_id, []))
    return result


def _daily_cash_for_today(project, sales_point):
    """Retrieve the sales point's local-day drawer, creating an unopened one."""
    business_date = project.local_date(timezone.now()).date()
    return DailyCash.objects.get_or_create(
        sales_point=sales_point,
        business_date=business_date,
    )


@group_required("admins", "project_manager")
def project_catalog(request, project_uuid):
    """Local-platform adapter: open or initialise the project's POS catalog.

    The Catalog model deliberately retains only ``project_uuid``; this view is
    the sole place that needs to know about the local Project model.
    """
    project = _project_for_pos_management(request, project_uuid)

    catalog = Catalog.objects.filter(project_uuid=project.uuid).order_by("id").first()
    if catalog is None:
        catalog = Catalog.objects.create(
            project_uuid=project.uuid,
            name="TPV",
            currency=_currency_from_project(project),
        )
        messages.success(request, _("Catálogo TPV creado para {}.").format(project.name))
    return redirect("pos:catalog-detail", catalog_uuid=catalog.uuid)


def _save_sales_point_form(form, project_uuid):
    point = form.save(commit=False)
    point.project_uuid = project_uuid
    point.save()
    ReceiptProfile.objects.update_or_create(
        sales_point=point,
        defaults={
            "header": form.cleaned_data["receipt_header"],
            "footer": form.cleaned_data["receipt_footer"],
        },
    )
    return point


@group_required("admins", "project_manager")
def project_sales_points(request, project_uuid):
    project = _project_for_pos_management(request, project_uuid)
    form = SalesPointForm(project_uuid=project.uuid, prefix="sales_point")
    edit_form = None
    edit_point = None
    form_to_open = ""

    if request.method == "POST":
        form_type = request.POST.get("form_type")
        if form_type == "sales_point":
            form = SalesPointForm(request.POST, project_uuid=project.uuid, prefix="sales_point")
            form.instance.project_uuid = project.uuid
            if form.is_valid():
                _save_sales_point_form(form, project.uuid)
                messages.success(request, _("Punto de venta creado correctamente."))
                return redirect("pos:project-sales-points", project_uuid=project.uuid)
            form_to_open = "sales-point"
        elif form_type == "sales_point_edit":
            edit_point = get_object_or_404(
                SalesPoint, uuid=request.POST.get("sales_point_uuid", ""), project_uuid=project.uuid
            )
            edit_form = SalesPointForm(
                request.POST, instance=edit_point, project_uuid=project.uuid, prefix="edit_sales_point"
            )
            if edit_form.is_valid():
                _save_sales_point_form(edit_form, project.uuid)
                messages.success(request, _("Punto de venta actualizado correctamente."))
                return redirect("pos:project-sales-points", project_uuid=project.uuid)
            form_to_open = "edit-sales-point"

    if edit_form is None and request.GET.get("edit"):
        edit_point = SalesPoint.objects.filter(uuid=request.GET["edit"], project_uuid=project.uuid).first()
        if edit_point is not None:
            edit_form = SalesPointForm(
                instance=edit_point, project_uuid=project.uuid, prefix="edit_sales_point"
            )
            form_to_open = "edit-sales-point"

    return render(request, "pos/sales_point_list.html", {
        "active": "pos",
        "project": project,
        "sales_points": SalesPoint.objects.filter(project_uuid=project.uuid).select_related("catalog"),
        "form": form,
        "edit_form": edit_form,
        "edit_point": edit_point,
        "form_to_open": form_to_open,
    })


def _ticket_for_management(project, order_uuid):
    return get_object_or_404(
        Order.objects.select_related("sales_point", "service_table"),
        uuid=order_uuid,
        project_uuid=project.uuid,
        status=Order.Status.PAID,
    )


@group_required("admins", "project_manager")
def project_tickets(request, project_uuid):
    project = _project_for_pos_management(request, project_uuid)
    sales_points = SalesPoint.objects.filter(project_uuid=project.uuid).order_by("position", "name")
    tickets = Order.objects.filter(
        project_uuid=project.uuid, status=Order.Status.PAID
    ).select_related("sales_point", "service_table").prefetch_related("lines", "payments")
    selected_sales_point = request.GET.get("sales_point", "")
    if selected_sales_point:
        tickets = tickets.filter(sales_point__uuid=selected_sales_point)
    selected_date = parse_date(request.GET.get("date", ""))
    if selected_date:
        tickets = tickets.filter(paid_at__date=selected_date)
    return render(request, "pos/ticket_list.html", {
        "active": "pos",
        "project": project,
        "sales_points": sales_points,
        "tickets": tickets,
        "selected_sales_point": selected_sales_point,
        "selected_date": selected_date.isoformat() if selected_date else "",
    })


@group_required("admins", "project_manager")
def project_ticket_detail(request, project_uuid, order_uuid):
    project = _project_for_pos_management(request, project_uuid)
    order = _ticket_for_management(project, order_uuid)
    return render(request, "pos/ticket_detail.html", {
        "active": "pos",
        "project": project,
        "order": order,
        "lines": order.lines.all(),
        "payments": order.payments.all(),
    })


@group_required("admins", "project_manager")
def project_ticket_print(request, project_uuid, order_uuid):
    project = _project_for_pos_management(request, project_uuid)
    order = _ticket_for_management(project, order_uuid)
    try:
        receipt_profile = order.sales_point.receipt_profile
    except ReceiptProfile.DoesNotExist:
        receipt_profile = None
    return render(request, "pos/tpv/receipt.html", {
        "project": project,
        "order": order,
        "lines": order.lines.all(),
        "payments": order.payments.all(),
        "receipt_profile": receipt_profile,
    })


@require_POST
@group_required("admins", "project_manager")
def sales_point_delete(request, project_uuid, sales_point_uuid):
    project = _project_for_pos_management(request, project_uuid)
    point = get_object_or_404(SalesPoint, uuid=sales_point_uuid, project_uuid=project.uuid)
    point.delete()
    messages.success(request, _("Punto de venta eliminado correctamente."))
    return redirect("pos:project-sales-points", project_uuid=project.uuid)


@require_POST
@group_required("admins", "project_manager")
def project_sales_points_import(request, project_uuid):
    project = _project_for_pos_management(request, project_uuid)
    from .integrations.legacy_sales_points import import_legacy_sales_points

    result = import_legacy_sales_points(project.uuid)
    messages.success(
        request,
        _("Importación completada: {} puntos nuevos y {} actualizados.").format(
            result["created"], result["updated"]
        ),
    )
    return redirect("pos:project-sales-points", project_uuid=project.uuid)


def tpv_access(request, project_uuid):
    """Project-specific TPV welcome screen, intentionally available without a session."""
    project = _public_tpv_project(project_uuid)
    return render(request, "pos/tpv/access.html", {
        "project": project,
    })


def tpv_login_form(request, project_uuid):
    project = _public_tpv_project(project_uuid)
    if _is_project_waiter(request, project):
        return redirect("pos:tpv-sales-points", project_uuid=project.uuid)
    return render(request, "pos/tpv/login.html", {"project": project})


@require_POST
def tpv_login(request, project_uuid):
    project = _public_tpv_project(project_uuid)
    user = auth.authenticate(
        request,
        username=request.POST.get("username", "").strip(),
        password=request.POST.get("password", ""),
    )
    if user is None:
        return render(request, "pos/tpv/login.html", {
            "project": project,
            "error": _("Usuario o contraseña incorrectos."),
        })
    from web.models import Waiter
    if not user.groups.filter(name="waiters").exists() or not Waiter.objects.filter(
        username=user.username, project_uuid=project.uuid
    ).exists():
        return render(request, "pos/tpv/login.html", {
            "project": project,
            "error": _("Este usuario no tiene acceso a este TPV."),
        })
    auth.login(request, user)
    return redirect("pos:tpv-sales-points", project_uuid=project.uuid)


@require_POST
def tpv_logout(request, project_uuid):
    project = _public_tpv_project(project_uuid)
    auth.logout(request)
    return redirect("pos:tpv-access", project_uuid=project.uuid)


@tpv_waiter_required
def tpv_sales_points(request, project_uuid):
    project = _project_for_tpv_access(request, project_uuid)
    return render(request, "pos/tpv/sales_points.html", {
        "project": project,
        "sales_points": SalesPoint.objects.filter(project_uuid=project.uuid, active=True),
    })


@tpv_waiter_required
def tpv_tables(request, project_uuid, sales_point_uuid):
    project = _project_for_tpv_access(request, project_uuid)
    sales_point = _sales_point_for_management(project, sales_point_uuid)
    if not sales_point.uses_tables:
        return redirect("pos:tpv-sales-points", project_uuid=project.uuid)
    daily_cash, created = _daily_cash_for_today(project, sales_point)
    if not daily_cash.is_opened:
        return redirect(
            "pos:tpv-cash-opening",
            project_uuid=project.uuid,
            sales_point_uuid=sales_point.uuid,
        )
    open_orders = Order.objects.filter(
        sales_point=sales_point,
        service_table_id=OuterRef("pk"),
        status=Order.Status.OPEN,
    )
    return render(request, "pos/tpv/tables.html", {
        "project": project,
        "sales_point": sales_point,
        "tables": sales_point.service_tables.filter(active=True).annotate(
            has_open_order=Exists(open_orders)
        ),
    })


@tpv_waiter_required
def tpv_cash_opening(request, project_uuid, sales_point_uuid):
    project = _project_for_tpv_access(request, project_uuid)
    sales_point = _sales_point_for_management(project, sales_point_uuid)
    daily_cash, created = _daily_cash_for_today(project, sales_point)
    if daily_cash.is_opened:
        if sales_point.uses_tables:
            return redirect("pos:tpv-tables", project_uuid=project.uuid, sales_point_uuid=sales_point.uuid)
        return redirect("pos:tpv-sales-points", project_uuid=project.uuid)

    if request.method == "POST":
        form = DailyCashOpeningForm(request.POST, instance=daily_cash)
        if form.is_valid():
            daily_cash = form.save(commit=False)
            daily_cash.opened_by = request.user.username
            daily_cash.opened_at = timezone.now()
            daily_cash.save(update_fields=("opening_amount", "opened_by", "opened_at", "updated_at"))
            messages.success(request, _("Caja diaria abierta correctamente."))
            if sales_point.uses_tables:
                return redirect("pos:tpv-tables", project_uuid=project.uuid, sales_point_uuid=sales_point.uuid)
            return redirect("pos:tpv-sales-points", project_uuid=project.uuid)
    else:
        form = DailyCashOpeningForm(instance=daily_cash)
    return render(request, "pos/tpv/cash_opening.html", {
        "project": project,
        "sales_point": sales_point,
        "daily_cash": daily_cash,
        "form": form,
    })


@require_POST
@tpv_waiter_required
def tpv_open_order(request, project_uuid, sales_point_uuid):
    project = _project_for_tpv_access(request, project_uuid)
    sales_point = _sales_point_for_management(project, sales_point_uuid)
    if sales_point.catalog_id is None:
        messages.error(request, _("El punto de venta no tiene un catálogo asignado."))
        return redirect("pos:tpv-sales-points", project_uuid=project.uuid)
    daily_cash, created = _daily_cash_for_today(project, sales_point)
    if not daily_cash.is_opened:
        return redirect(
            "pos:tpv-cash-opening",
            project_uuid=project.uuid,
            sales_point_uuid=sales_point.uuid,
        )
    service_table = None
    table_uuid = request.POST.get("service_table_uuid", "")
    if table_uuid:
        service_table = get_object_or_404(
            sales_point.service_tables, uuid=table_uuid, active=True
        )
    try:
        order, _ = get_or_open_order(
            sales_point=sales_point,
            service_table=service_table,
            opened_by=request.user.username,
        )
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("pos:tpv-sales-points", project_uuid=project.uuid)
    return redirect("pos:tpv-order", project_uuid=project.uuid, order_uuid=order.uuid)


def _tpv_order_for_access(request, project_uuid, order_uuid):
    project = _project_for_tpv_access(request, project_uuid)
    order = get_object_or_404(
        Order.objects.select_related("sales_point", "service_table", "sales_point__catalog"),
        uuid=order_uuid,
        project_uuid=project.uuid,
    )
    return project, order


@tpv_waiter_required
def tpv_order(request, project_uuid, order_uuid):
    project, order = _tpv_order_for_access(request, project_uuid, order_uuid)
    if order.status != Order.Status.OPEN:
        return redirect("pos:tpv-checkout", project_uuid=project.uuid, order_uuid=order.uuid)
    catalog = order.sales_point.catalog
    if catalog is None:
        messages.error(request, _("El punto de venta no tiene un catálogo asignado."))
        return redirect("pos:tpv-sales-points", project_uuid=project.uuid)
    categories = catalog.categories.filter(active=True).prefetch_related("products")
    return render(request, "pos/tpv/order.html", {
        "project": project,
        "order": order,
        "categories": categories,
        "lines": order.lines.select_related("product").all(),
    })


@tpv_waiter_required
def tpv_checkout(request, project_uuid, order_uuid):
    project, order = _tpv_order_for_access(request, project_uuid, order_uuid)
    payments = order.payments.select_related("payment_method").all()
    if order.status == Order.Status.PAID:
        return render(request, "pos/tpv/checkout.html", {
            "project": project,
            "order": order,
            "payments": payments,
            "completed": True,
        })

    payment_methods = ensure_default_payment_methods(order.sales_point)
    daily_cash, created = _daily_cash_for_today(project, order.sales_point)
    if not daily_cash.is_opened:
        return redirect(
            "pos:tpv-cash-opening",
            project_uuid=project.uuid,
            sales_point_uuid=order.sales_point.uuid,
        )

    form = OrderPaymentForm(
        request.POST or None,
        sales_point=order.sales_point,
        balance=order.balance,
    )
    if request.method == "POST" and form.is_valid():
        try:
            record_payment(
                order=order,
                payment_method=form.cleaned_data["payment_method"],
                amount=form.cleaned_data["amount"],
                daily_cash=daily_cash,
                received_by=request.user.username,
            )
            return redirect("pos:tpv-checkout", project_uuid=project.uuid, order_uuid=order.uuid)
        except ValueError as exc:
            form.add_error(None, str(exc))

    return render(request, "pos/tpv/checkout.html", {
        "project": project,
        "order": order,
        "payments": payments,
        "payment_methods": payment_methods,
        "form": form,
        "completed": False,
    })


@tpv_waiter_required
def tpv_receipt(request, project_uuid, order_uuid):
    project, order = _tpv_order_for_access(request, project_uuid, order_uuid)
    if order.status != Order.Status.PAID:
        return redirect("pos:tpv-checkout", project_uuid=project.uuid, order_uuid=order.uuid)
    try:
        receipt_profile = order.sales_point.receipt_profile
    except ReceiptProfile.DoesNotExist:
        receipt_profile = None
    return render(request, "pos/tpv/receipt.html", {
        "project": project,
        "order": order,
        "lines": order.lines.all(),
        "payments": order.payments.all(),
        "receipt_profile": receipt_profile,
    })


@require_POST
@tpv_waiter_required
def tpv_add_product(request, project_uuid, order_uuid, product_uuid):
    _, order = _tpv_order_for_access(request, project_uuid, order_uuid)
    product = get_object_or_404(Product, uuid=product_uuid)
    try:
        add_product(order=order, product=product)
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("pos:tpv-order", project_uuid=project_uuid, order_uuid=order.uuid)


@require_POST
@tpv_waiter_required
def tpv_remove_line(request, project_uuid, order_uuid, line_id):
    _, order = _tpv_order_for_access(request, project_uuid, order_uuid)
    line = get_object_or_404(OrderLine, pk=line_id)
    try:
        remove_line(order=order, line=line)
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("pos:tpv-order", project_uuid=project_uuid, order_uuid=order.uuid)


def _sales_point_for_management(project, sales_point_uuid):
    return get_object_or_404(
        SalesPoint, uuid=sales_point_uuid, project_uuid=project.uuid
    )


@group_required("admins", "project_manager")
def service_tables(request, project_uuid, sales_point_uuid):
    project = _project_for_pos_management(request, project_uuid)
    sales_point = _sales_point_for_management(project, sales_point_uuid)
    form = ServiceTableForm(prefix="service_table")
    range_form = ServiceTableRangeForm(prefix="table_range")
    edit_form = None
    edit_table = None
    form_to_open = ""

    if request.method == "POST":
        form_type = request.POST.get("form_type")
        if form_type == "service_table":
            form = ServiceTableForm(request.POST, prefix="service_table")
            if form.is_valid():
                table = form.save(commit=False)
                table.sales_point = sales_point
                table.save()
                if not sales_point.uses_tables:
                    sales_point.uses_tables = True
                    sales_point.save(update_fields=("uses_tables",))
                messages.success(request, _("Mesa creada correctamente."))
                return redirect("pos:service-tables", project_uuid=project.uuid, sales_point_uuid=sales_point.uuid)
            form_to_open = "service-table"
        elif form_type == "service_table_range":
            range_form = ServiceTableRangeForm(request.POST, prefix="table_range")
            if range_form.is_valid():
                prefix = range_form.cleaned_data["prefix"].strip()
                for number in range(range_form.cleaned_data["start"], range_form.cleaned_data["end"] + 1):
                    ServiceTable.objects.create(
                        sales_point=sales_point,
                        name="{} {}".format(prefix, number),
                        position=number,
                        capacity=range_form.cleaned_data["capacity"],
                        active=range_form.cleaned_data["active"],
                    )
                if not sales_point.uses_tables:
                    sales_point.uses_tables = True
                    sales_point.save(update_fields=("uses_tables",))
                messages.success(request, _("Mesas creadas correctamente."))
                return redirect("pos:service-tables", project_uuid=project.uuid, sales_point_uuid=sales_point.uuid)
            form_to_open = "table-range"
        elif form_type == "service_table_edit":
            edit_table = get_object_or_404(
                sales_point.service_tables, uuid=request.POST.get("service_table_uuid", "")
            )
            edit_form = ServiceTableForm(request.POST, instance=edit_table, prefix="edit_service_table")
            if edit_form.is_valid():
                edit_form.save()
                messages.success(request, _("Mesa actualizada correctamente."))
                return redirect("pos:service-tables", project_uuid=project.uuid, sales_point_uuid=sales_point.uuid)
            form_to_open = "edit-service-table"

    if edit_form is None and request.GET.get("edit"):
        edit_table = sales_point.service_tables.filter(uuid=request.GET["edit"]).first()
        if edit_table is not None:
            edit_form = ServiceTableForm(instance=edit_table, prefix="edit_service_table")
            form_to_open = "edit-service-table"

    return render(request, "pos/service_table_list.html", {
        "active": "pos",
        "project": project,
        "sales_point": sales_point,
        "tables": sales_point.service_tables.all(),
        "form": form,
        "range_form": range_form,
        "edit_form": edit_form,
        "edit_table": edit_table,
        "form_to_open": form_to_open,
    })


@require_POST
@group_required("admins", "project_manager")
def service_table_delete(request, project_uuid, sales_point_uuid, table_uuid):
    project = _project_for_pos_management(request, project_uuid)
    sales_point = _sales_point_for_management(project, sales_point_uuid)
    table = get_object_or_404(sales_point.service_tables, uuid=table_uuid)
    table.delete()
    messages.success(request, _("Mesa eliminada correctamente."))
    return redirect("pos:service-tables", project_uuid=project.uuid, sales_point_uuid=sales_point.uuid)


@require_POST
@group_required("admins", "project_manager")
def service_tables_import(request, project_uuid, sales_point_uuid):
    project = _project_for_pos_management(request, project_uuid)
    sales_point = _sales_point_for_management(project, sales_point_uuid)
    from .integrations.legacy_tables import import_legacy_tables

    result = import_legacy_tables(sales_point)
    if not result["available"]:
        messages.error(request, _("Este punto de venta no procede del TPV actual."))
    else:
        if (result["created"] or result["updated"]) and not sales_point.uses_tables:
            sales_point.uses_tables = True
            sales_point.save(update_fields=("uses_tables",))
        messages.success(
            request,
            _("Importación completada: {} mesas nuevas y {} actualizadas.").format(
                result["created"], result["updated"]
            ),
        )
    return redirect("pos:service-tables", project_uuid=project.uuid, sales_point_uuid=sales_point.uuid)


@group_required("admins")
def catalog_list(request):
    if not _is_pos_admin(request):
        raise PermissionDenied
    if request.method == "POST":
        form = CatalogForm(request.POST)
        if form.is_valid():
            catalog = form.save()
            messages.success(request, _("Catálogo TPV creado correctamente."))
            return redirect("pos:catalog-detail", catalog_uuid=catalog.uuid)
    else:
        form = CatalogForm(initial={"currency": "EUR", "active": True})

    return render(request, "pos/catalog_list.html", {
        "active": "pos",
        "catalogs": Catalog.objects.all(),
        "form": form,
    })


@group_required("admins", "project_manager")
def catalog_detail(request, catalog_uuid):
    catalog = _catalog_for_management(request, catalog_uuid)
    category_form = ProductCategoryForm(catalog=catalog, prefix="category")
    product_form = ProductForm(catalog=catalog, prefix="product")
    category_edit_form = None
    edit_category = None
    product_edit_form = None
    edit_product = None
    form_to_open = ""

    if request.method == "POST":
        form_type = request.POST.get("form_type")
        if form_type == "category":
            category_form = ProductCategoryForm(request.POST, catalog=catalog, prefix="category")
            if category_form.is_valid():
                category = category_form.save(commit=False)
                category.catalog = catalog
                category.save()
                messages.success(request, _("Familia creada correctamente."))
                return redirect("pos:catalog-detail", catalog_uuid=catalog.uuid)
            form_to_open = "category"
        elif form_type == "category_edit":
            edit_category = get_object_or_404(
                catalog.categories, uuid=request.POST.get("category_uuid", "")
            )
            category_edit_form = ProductCategoryForm(
                request.POST, instance=edit_category, catalog=catalog, prefix="edit_category"
            )
            if category_edit_form.is_valid():
                category_edit_form.save()
                messages.success(request, _("Familia actualizada correctamente."))
                url = reverse("pos:catalog-detail", kwargs={"catalog_uuid": catalog.uuid})
                return_category = request.POST.get("return_category", "")
                if return_category:
                    url = "{}?category={}".format(url, return_category)
                return redirect(url)
            form_to_open = "edit-category"
        elif form_type == "product":
            product_form = ProductForm(request.POST, catalog=catalog, prefix="product")
            if product_form.is_valid():
                product = product_form.save(commit=False)
                product.catalog = catalog
                product.save()
                messages.success(request, _("Producto creado correctamente."))
                return redirect("pos:catalog-detail", catalog_uuid=catalog.uuid)
            form_to_open = "product"
        elif form_type == "product_edit":
            edit_product = get_object_or_404(
                catalog.products, uuid=request.POST.get("product_uuid", "")
            )
            product_edit_form = ProductForm(
                request.POST, instance=edit_product, catalog=catalog, prefix="edit_product"
            )
            if product_edit_form.is_valid():
                product_edit_form.save()
                messages.success(request, _("Producto actualizado correctamente."))
                url = reverse("pos:catalog-detail", kwargs={"catalog_uuid": catalog.uuid})
                return_category = request.POST.get("return_category", "")
                if return_category:
                    url = "{}?category={}".format(url, return_category)
                return redirect(url)
            form_to_open = "edit-product"

    categories = list(
        catalog.categories.select_related("parent")
        .annotate(product_count=Count("products"))
        .order_by("position", "name")
    )
    selected_category = None
    selected_category_uuid = request.GET.get("category", "") or request.POST.get(
        "return_category", ""
    )
    if selected_category_uuid:
        selected_category = next(
            (category for category in categories if str(category.uuid) == selected_category_uuid),
            None,
        )

    products = catalog.products.select_related("category")
    if selected_category is not None:
        products = products.filter(
            category_id__in=_category_subtree_ids(categories, selected_category.id)
        )

    if product_edit_form is None and request.GET.get("edit_product"):
        edit_product = catalog.products.filter(uuid=request.GET["edit_product"]).first()
        if edit_product is not None:
            product_edit_form = ProductForm(
                instance=edit_product, catalog=catalog, prefix="edit_product"
            )
            form_to_open = "edit-product"

    if category_edit_form is None and request.GET.get("edit_category"):
        edit_category = catalog.categories.filter(uuid=request.GET["edit_category"]).first()
        if edit_category is not None:
            category_edit_form = ProductCategoryForm(
                instance=edit_category, catalog=catalog, prefix="edit_category"
            )
            form_to_open = "edit-category"

    return render(request, "pos/catalog_detail.html", {
        "active": "pos",
        "catalog": catalog,
        "category_tree": _category_tree(categories),
        "products": products,
        "category_form": category_form,
        "category_edit_form": category_edit_form,
        "edit_category": edit_category,
        "product_form": product_form,
        "product_edit_form": product_edit_form,
        "edit_product": edit_product,
        "form_to_open": form_to_open,
        "selected_category": selected_category,
    })


@require_POST
@group_required("admins", "project_manager")
def catalog_import_contents(request, catalog_uuid):
    """Explicit migration action from the legacy Contents catalog."""
    from .integrations.contents_catalog import import_contents_catalog

    catalog = _catalog_for_management(request, catalog_uuid)
    result = import_contents_catalog(catalog)
    messages.success(
        request,
        _("Importación completada: {} familias y {} productos nuevos; {} familias y {} productos actualizados.").format(
            result["categories_created"],
            result["products_created"],
            result["categories_updated"],
            result["products_updated"],
        ),
    )
    return redirect("pos:catalog-detail", catalog_uuid=catalog.uuid)


def _catalog_redirect(catalog, category_uuid=""):
    url = reverse("pos:catalog-detail", kwargs={"catalog_uuid": catalog.uuid})
    return "{}?category={}".format(url, category_uuid) if category_uuid else url


@require_POST
@group_required("admins", "project_manager")
def product_delete(request, catalog_uuid, product_uuid):
    catalog = _catalog_for_management(request, catalog_uuid)
    product = get_object_or_404(catalog.products, uuid=product_uuid)
    product.delete()
    messages.success(request, _("Producto eliminado correctamente."))
    return redirect(_catalog_redirect(catalog, request.POST.get("return_category", "")))


@require_POST
@group_required("admins", "project_manager")
def category_delete(request, catalog_uuid, category_uuid):
    catalog = _catalog_for_management(request, catalog_uuid)
    category = get_object_or_404(catalog.categories, uuid=category_uuid)
    categories = list(catalog.categories.only("id", "parent_id"))
    category_ids = _category_subtree_ids(categories, category.id)
    product_count = catalog.products.filter(category_id__in=category_ids).count()
    with transaction.atomic():
        # Product order lines retain their commercial snapshot through SET_NULL;
        # only catalog products and the requested family branch are removed.
        catalog.products.filter(category_id__in=category_ids).delete()
        for item_id in reversed(category_ids):
            ProductCategory.objects.filter(pk=item_id, catalog=catalog).delete()
    messages.success(
        request,
        _("Familia eliminada: {} familias y {} productos eliminados.").format(
            len(category_ids), product_count
        ),
    )
    return redirect(_catalog_redirect(catalog, request.POST.get("return_category", "")))
