from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from padword.commons import get_param
from padword.decorators import group_required, is_project_manager_admin
from web.models import Project

from .forms import PlateTypeForm, VehiclePlateForm
from .models import PlateType, VehiclePlate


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


def _vehicle_plates(
    request, project, list_url, admin_mode=False, can_change_project=False,
    can_edit=None,
):
    if can_edit is None:
        can_edit = admin_mode

    edit_form = None
    edit_vehicle_plate = None

    if request.method == "POST":
        if can_edit and request.POST.get("form_type") == "edit":
            edit_vehicle_plate = get_object_or_404(
                VehiclePlate, id=request.POST.get("plate_id"), project=project
            )
            edit_form = VehiclePlateForm(
                request.POST, instance=edit_vehicle_plate, project=project
            )
            if edit_form.is_valid():
                edit_form.save()
                messages.success(request, "Matrícula actualizada correctamente.")
                return (
                    redirect(list_url, project_uuid=project.uuid)
                    if admin_mode else redirect(list_url)
                )
            form = VehiclePlateForm(project=project)
        else:
            form = VehiclePlateForm(request.POST, project=project)
            if form.is_valid():
                vehicle_plate = form.save(commit=False)
                vehicle_plate.project = project
                vehicle_plate.save()
                messages.success(request, "Matrícula registrada correctamente.")
                return redirect(list_url, project_uuid=project.uuid) if admin_mode else redirect(list_url)
    else:
        form = VehiclePlateForm(project=project)
        if can_edit and request.GET.get("edit"):
            edit_vehicle_plate = get_object_or_404(
                VehiclePlate, id=request.GET["edit"], project=project
            )
            edit_form = VehiclePlateForm(instance=edit_vehicle_plate, project=project)

    vehicle_plate_list = VehiclePlate.objects.filter(project=project).select_related(
        "plate_type"
    )
    return render(
        request,
        "vehicle_access/vehicle_plate_list.html",
        {
            "active": "vehicle-access",
            "form": form,
            "has_plate_types": form.fields["plate_type"].queryset.exists(),
            "project": project,
            "vehicle_plate_list": vehicle_plate_list,
            "admin_mode": admin_mode,
            "can_change_project": can_change_project,
            "can_edit": can_edit,
            "vehicle_plate_list_url": reverse(
                list_url,
                kwargs={"project_uuid": project.uuid} if admin_mode else None,
            ),
            "plate_types_url": reverse(
                "vehicle_access:admin-plate-types" if admin_mode else "vehicle_access:plate-types",
                kwargs={"project_uuid": project.uuid} if admin_mode else None,
            ),
            "edit_form": edit_form,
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
    if request.method != "POST":
        return redirect(list_url, project_uuid=project.uuid) if admin_mode else redirect(list_url)

    vehicle_plate = get_object_or_404(VehiclePlate, id=plate_id, project=project)
    vehicle_plate.delete()
    messages.success(request, "Matrícula eliminada correctamente.")
    return redirect(list_url, project_uuid=project.uuid) if admin_mode else redirect(list_url)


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
