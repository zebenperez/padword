from operator import attrgetter
from urllib.parse import urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, F, OrderBy, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from django.views.decorators.vary import vary_on_headers

from padword.commons import get_param
from padword.decorators import group_required, is_project_manager_admin
from web.models import Project

from .forms import PlateTypeForm, VehiclePlateForm
from .models import PlateType, VehiclePlate, normalize_plate


PLATE_TYPE_COLORS = ("permanente", "diario", "manana", "tarde", "nocturno", "other")
PLATE_RESULTS_TEMPLATE = "vehicle_access/vehicle_plate_results.html"
PLATE_SORT_COLUMNS = {
    "plate": (_("Matrícula"), ("plate_normalized",)),
    "type": (_("Tipo de acceso"), ("plate_type__name", "plate_normalized")),
    "hours": (
        _("Franja horaria"),
        ("plate_type__ini_hour", "plate_type__end_hour", "plate_normalized"),
    ),
}
PLATE_NULLABLE_SORT_FIELDS = {"plate_type__ini_hour", "plate_type__end_hour"}


def _plate_type_color(plate_type):
    name = plate_type.name.partition("(")[0]
    for label in (plate_type.code, name):
        color = slugify(label or "")
        if color in PLATE_TYPE_COLORS[:-1]:
            return color
    return "other"


def _recent_projects(request):
    project_uuids = request.session.get("vehicle_access_recent_projects", [])
    projects_by_uuid = {
        project.uuid: project
        for project in Project.objects.filter(uuid__in=project_uuids).select_related("company")
    }
    return [projects_by_uuid[uuid] for uuid in project_uuids if uuid in projects_by_uuid]


def _remember_project(request, project_uuid):
    project_uuids = request.session.get("vehicle_access_recent_projects", [])
    project_uuids = [uuid for uuid in project_uuids if uuid != project_uuid]
    request.session["vehicle_access_recent_projects"] = [project_uuid] + project_uuids[:4]


def _can_manage_all_projects(request):
    return (
        request.user.is_superuser
        or request.user.groups.filter(name="admins").exists()
        or is_project_manager_admin(request.user)
    )


def _plate_page_size(params):
    rows = params.get("rows")
    return int(rows) if rows in ("10", "25", "50") else 10


def _plate_sort(params):
    sort = params.get("sort", "plate")
    column = sort[1:] if sort.startswith("-") else sort
    return sort if column in PLATE_SORT_COLUMNS else "plate"


def _plate_ordering(sort):
    descending = sort.startswith("-")
    column = sort[1:] if descending else sort
    fields = PLATE_SORT_COLUMNS[column][1]
    return [
        OrderBy(
            F(field),
            descending=descending,
            nulls_last=True if field in PLATE_NULLABLE_SORT_FIELDS else None,
        )
        for field in fields
    ]


def _plate_page_after_add(plates, vehicle_plate, rows, sort):
    # Count the rows that precede this plate in the selected order, including ties.
    earlier = Q()
    tied = Q()
    for order in _plate_ordering(sort):
        field = order.expression.name
        value = attrgetter(field.replace("__", "."))(vehicle_plate)
        if value is None:
            earlier |= tied & Q(**{f"{field}__isnull": False})
        else:
            lookup = "gt" if order.descending else "lt"
            earlier |= tied & Q(**{f"{field}__{lookup}": value})
        tied &= Q(**{field: value})
    return plates.filter(earlier).count() // rows + 1


def _plate_sort_headers(list_url, filters, rows):
    sort = filters["sort"]
    headers = []
    for key, (label, _) in PLATE_SORT_COLUMNS.items():
        descending = f"-{key}"
        if sort == key:
            current_order, next_sort = "ascending", descending
        elif sort == descending:
            current_order, next_sort = "descending", key
        else:
            current_order, next_sort = None, key
        query = urlencode({**filters, "rows": rows, "sort": next_sort})
        headers.append({"label": label, "order": current_order, "url": f"{list_url}?{query}"})
    return headers


def _redirect_to_plate_list(url, params):
    query = urlencode({
        key: params[key] for key in ("q", "type", "rows", "sort", "page") if key in params
    })
    return redirect(f"{url}?{query}" if query else url)


def _plate_list_context(context, plates, params):
    plate_types = context["plate_types"]
    type_ids = {str(plate_type.pk): plate_type.pk for plate_type, _ in plate_types}
    selected_type = type_ids.get(params.get("type"))
    query = params.get("q", "").strip()
    matching = plates
    if normalized_query := normalize_plate(query):
        matching = matching.filter(plate_normalized__contains=normalized_query)
    type_counts = {
        entry["plate_type_id"]: entry["total"]
        for entry in matching.order_by().values("plate_type_id").annotate(total=Count("pk"))
    }
    search_total = sum(type_counts.values())
    filtered = matching.filter(plate_type_id=selected_type) if selected_type else matching

    rows = _plate_page_size(params)
    sort = _plate_sort(params)
    paginator = Paginator(filtered.order_by(*_plate_ordering(sort)).select_related("plate_type"), rows)
    items = paginator.get_page(params.get("page"))
    filters = {name: value for name, value in (("q", query), ("type", selected_type)) if value}
    filters["sort"] = sort
    pagination_query = "?" + urlencode({**filters, "rows": rows}) + "&page="
    page_query = pagination_query + str(items.number)
    paginated_url = context["vehicle_plate_list_url"] + page_query
    type_colors = {plate_type.pk: color for plate_type, color in plate_types}
    return {
        **context,
        "items": items,
        "rows": rows,
        "search_query": query,
        "search_total": search_total,
        "sort": sort,
        "sort_headers": _plate_sort_headers(context["vehicle_plate_list_url"], filters, rows),
        "selected_type": selected_type,
        "type_counts": {"": search_total, **type_counts},
        "plate_type_filters": [
            (plate_type, color, type_counts.get(plate_type.pk, 0))
            for plate_type, color in plate_types
        ],
        "vehicle_plate_rows": [
            (plate, type_colors.get(plate.plate_type_id, "other")) for plate in items
        ],
        "has_plates": bool(search_total) or (bool(normalized_query) and plates.exists()),
        "page_query": page_query,
        "paginated_url": paginated_url,
        "pagination_url": context["vehicle_plate_list_url"] + pagination_query,
        "pagination_fields": filters,
        "pagination_numbers": range(
            max(1, items.number - 2), min(paginator.num_pages, items.number + 2) + 1
        ),
    }


def _plate_results(request, list_context):
    return {
        "results": render_to_string(PLATE_RESULTS_TEMPLATE, list_context, request=request),
        "url": list_context["paginated_url"],
        "rows": list_context["rows"],
        "selected_type": list_context["selected_type"],
        "type_counts": list_context["type_counts"],
    }


@vary_on_headers("Accept")
def _vehicle_plates(
    request, project, list_url, admin_mode=False, can_change_project=False,
    can_edit=None,
):
    if can_edit is None:
        can_edit = admin_mode

    url_kwargs = {"project_uuid": project.uuid} if admin_mode else None
    page_url = reverse(list_url, kwargs=url_kwargs)
    plates = VehiclePlate.objects.filter(project=project)
    plate_types = sorted(
        (
            (plate_type, _plate_type_color(plate_type))
            for plate_type in PlateType.objects.available_for_project(project)
        ),
        key=lambda item: PLATE_TYPE_COLORS.index(item[1]),
    )
    context = {
        "active": "vehicle-access",
        "project": project,
        "admin_mode": admin_mode,
        "can_change_project": can_change_project,
        "can_edit": can_edit,
        "plate_types": plate_types,
        "vehicle_plate_list_url": page_url,
        "plate_types_url": reverse(
            "vehicle_access:admin-plate-types" if admin_mode else "vehicle_access:plate-types",
            kwargs=url_kwargs,
        ),
    }
    wants_json = request.headers.get("Accept") == "application/json"
    if request.method == "GET" and wants_json:
        list_context = _plate_list_context(context, plates, request.GET)
        return JsonResponse(_plate_results(request, list_context))

    edit_vehicle_plate = None
    if request.method == "POST":
        if can_edit and request.POST.get("form_type") == "edit":
            edit_vehicle_plate = get_object_or_404(
                VehiclePlate, id=request.POST.get("plate_id"), project=project
            )
            form = VehiclePlateForm(
                request.POST, instance=edit_vehicle_plate, project=project
            )
            if form.is_valid():
                form.save()
                messages.success(request, "Matrícula actualizada correctamente.")
                return _redirect_to_plate_list(page_url, request.GET)
        else:
            form = VehiclePlateForm(request.POST, project=project)
            if form.is_valid():
                vehicle_plate = form.save(commit=False)
                vehicle_plate.project = project
                vehicle_plate.save()
                rows = _plate_page_size(request.GET)
                sort = _plate_sort(request.GET)
                added_params = {
                    "rows": str(rows),
                    "sort": sort,
                    "page": _plate_page_after_add(plates, vehicle_plate, rows, sort),
                }
                if wants_json:
                    list_context = _plate_list_context(context, plates, added_params)
                    row = render_to_string(
                        "vehicle_access/vehicle_plate_row.html",
                        {
                            **list_context,
                            "vehicle_plate": vehicle_plate,
                            "color": _plate_type_color(vehicle_plate.plate_type),
                            "is_new": True,
                        },
                        request=request,
                    )
                    return JsonResponse({
                        **_plate_results(request, list_context),
                        "row": row,
                    }, status=201)
                messages.success(request, "Matrícula registrada correctamente.")
                return _redirect_to_plate_list(page_url, added_params)
            if wants_json:
                return JsonResponse({"errors": form.errors.get_json_data()}, status=400)
    else:
        if can_edit and request.GET.get("edit"):
            edit_vehicle_plate = get_object_or_404(
                VehiclePlate, id=request.GET["edit"], project=project
            )
        form = VehiclePlateForm(instance=edit_vehicle_plate, project=project)

    return render(
        request,
        "vehicle_access/vehicle_plate_list.html",
        {
            **_plate_list_context(context, plates, request.GET),
            "form": form,
            "form_open": (
                edit_vehicle_plate is not None or form.is_bound or request.GET.get("add") == "1"
            ),
            "edit_vehicle_plate": edit_vehicle_plate,
        },
    )


@group_required("projects", "admins")
def vehicle_plates(request):
    if request.user.is_superuser or request.user.groups.filter(name="admins").exists():
        return redirect("vehicle_access:admin-projects")
    project = get_object_or_404(Project, id=request.project_id)
    return _vehicle_plates(
        request,
        project,
        "vehicle_access:vehicle-plates",
        can_edit=True,
    )


def _vehicle_plate_remove(request, project, plate_id, list_url, admin_mode=False):
    url_kwargs = {"project_uuid": project.uuid} if admin_mode else None
    page_url = reverse(list_url, kwargs=url_kwargs)
    if request.method != "POST":
        return redirect(page_url)

    vehicle_plate = get_object_or_404(VehiclePlate, id=plate_id, project=project)
    vehicle_plate.delete()
    messages.success(request, "Matrícula eliminada correctamente.")
    return _redirect_to_plate_list(page_url, request.GET)


def _plate_types(request, project, list_url, admin_mode=False, can_change_project=False):
    edit_form = None
    edit_plate_type = None

    if request.method == "POST":
        if request.POST.get("form_type") == "edit":
            edit_plate_type = get_object_or_404(
                PlateType, id=request.POST.get("plate_type_id"), project=project
            )
            edit_form = PlateTypeForm(
                request.POST, instance=edit_plate_type, project=project
            )
            if edit_form.is_valid():
                edit_form.save()
                messages.success(request, "Tipo de matrícula actualizado correctamente.")
                return redirect(list_url, project_uuid=project.uuid) if admin_mode else redirect(list_url)
            form = PlateTypeForm(project=project)
        else:
            form = PlateTypeForm(request.POST, project=project)
            if form.is_valid():
                plate_type = form.save(commit=False)
                plate_type.project = project
                plate_type.save()
                messages.success(request, "Tipo de matrícula creado correctamente.")
                return redirect(list_url, project_uuid=project.uuid) if admin_mode else redirect(list_url)
    else:
        form = PlateTypeForm(project=project)
        if request.GET.get("edit"):
            edit_plate_type = get_object_or_404(
                PlateType, id=request.GET["edit"], project=project
            )
            edit_form = PlateTypeForm(instance=edit_plate_type, project=project)

    return render(request, "vehicle_access/plate_type_list.html", {
        "active": "vehicle-access",
        "project": project,
        "plate_type_list": PlateType.objects.filter(project=project),
        "form": form,
        "edit_form": edit_form,
        "edit_plate_type": edit_plate_type,
        "admin_mode": admin_mode,
        "can_change_project": can_change_project,
        "plate_type_list_url": reverse(
            list_url,
            kwargs={"project_uuid": project.uuid} if admin_mode else None,
        ),
        "vehicle_plate_list_url": reverse(
            "vehicle_access:admin-vehicle-plates" if admin_mode else "vehicle_access:vehicle-plates",
            kwargs={"project_uuid": project.uuid} if admin_mode else None,
        ),
    })


def _plate_type_remove(request, project, plate_type_id, list_url, admin_mode=False):
    if request.method != "POST":
        return redirect(list_url, project_uuid=project.uuid) if admin_mode else redirect(list_url)

    plate_type = get_object_or_404(PlateType, id=plate_type_id, project=project)
    try:
        plate_type.delete()
    except Exception:
        messages.error(request, "No se puede eliminar un tipo que está en uso.")
    else:
        messages.success(request, "Tipo de matrícula eliminado correctamente.")
    return redirect(list_url, project_uuid=project.uuid) if admin_mode else redirect(list_url)


@group_required("projects")
def vehicle_plate_remove(request, plate_id):
    project = get_object_or_404(Project, id=request.project_id)
    return _vehicle_plate_remove(request, project, plate_id, "vehicle_access:vehicle-plates")


@group_required("projects", "admins")
def plate_types(request):
    if _can_manage_all_projects(request):
        return redirect("vehicle_access:admin-projects")
    project = get_object_or_404(Project, id=request.project_id)
    return _plate_types(request, project, "vehicle_access:plate-types")


@group_required("projects", "admins")
def plate_type_remove(request, plate_type_id):
    if _can_manage_all_projects(request):
        return redirect("vehicle_access:admin-projects")
    project = get_object_or_404(Project, id=request.project_id)
    return _plate_type_remove(
        request, project, plate_type_id, "vehicle_access:plate-types"
    )


@group_required("projects", "admins")
def admin_projects(request):
    if not _can_manage_all_projects(request):
        project = get_object_or_404(Project, id=getattr(request, "project_id", None))
        return redirect("vehicle_access:admin-vehicle-plates", project_uuid=project.uuid)

    return render(request, "vehicle_access/admin_projects.html", {
        "projects": _recent_projects(request),
        "active": "vehicle-access",
    })


@group_required("admins")
def admin_projects_search(request):
    name = get_param(request.GET, "project_search_name").strip()
    projects = Project.objects.filter(name__icontains=name).select_related("company")[:15] if len(name) >= 3 else []
    return render(request, "vehicle_access/admin_projects_list.html", {
        "projects": projects,
        "searching": True,
        "minimum_characters": len(name) < 3,
    })


@group_required("projects", "admins")
def admin_vehicle_plates(request, project_uuid):
    if _can_manage_all_projects(request):
        project = get_object_or_404(Project, uuid=project_uuid)
        _remember_project(request, project.uuid)
    else:
        project = get_object_or_404(
            Project, uuid=project_uuid, id=getattr(request, "project_id", None)
        )
    return _vehicle_plates(
        request,
        project,
        "vehicle_access:admin-vehicle-plates",
        admin_mode=True,
        can_change_project=_can_manage_all_projects(request),
    )


@group_required("projects", "admins")
def admin_vehicle_plate_remove(request, project_uuid, plate_id):
    if _can_manage_all_projects(request):
        project = get_object_or_404(Project, uuid=project_uuid)
    else:
        project = get_object_or_404(
            Project, uuid=project_uuid, id=getattr(request, "project_id", None)
        )
    return _vehicle_plate_remove(
        request,
        project,
        plate_id,
        "vehicle_access:admin-vehicle-plates",
        admin_mode=True,
    )


@group_required("projects", "admins")
def admin_plate_types(request, project_uuid):
    if _can_manage_all_projects(request):
        project = get_object_or_404(Project, uuid=project_uuid)
    else:
        project = get_object_or_404(
            Project, uuid=project_uuid, id=getattr(request, "project_id", None)
        )
    return _plate_types(
        request,
        project,
        "vehicle_access:admin-plate-types",
        admin_mode=True,
        can_change_project=_can_manage_all_projects(request),
    )


@group_required("projects", "admins")
def admin_plate_type_remove(request, project_uuid, plate_type_id):
    if _can_manage_all_projects(request):
        project = get_object_or_404(Project, uuid=project_uuid)
    else:
        project = get_object_or_404(
            Project, uuid=project_uuid, id=getattr(request, "project_id", None)
        )
    return _plate_type_remove(
        request,
        project,
        plate_type_id,
        "vehicle_access:admin-plate-types",
        admin_mode=True,
    )
