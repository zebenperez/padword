from django.urls import path

from . import views


app_name = "vehicle_access"

urlpatterns = [
    path("", views.vehicle_plates, name="vehicle-plates"),
    path("<int:plate_id>/remove/", views.vehicle_plate_remove, name="vehicle-plate-remove"),
    path("types/", views.plate_types, name="plate-types"),
    path("types/<int:plate_type_id>/remove/", views.plate_type_remove, name="plate-type-remove"),
    path("admin/", views.admin_projects, name="admin-projects"),
    path("admin/search/", views.admin_projects_search, name="admin-projects-search"),
    path("admin/<slug:project_uuid>/", views.admin_vehicle_plates, name="admin-vehicle-plates"),
    path("admin/<slug:project_uuid>/types/", views.admin_plate_types, name="admin-plate-types"),
    path(
        "admin/<slug:project_uuid>/<int:plate_id>/remove/",
        views.admin_vehicle_plate_remove,
        name="admin-vehicle-plate-remove",
    ),
    path(
        "admin/<slug:project_uuid>/types/<int:plate_type_id>/remove/",
        views.admin_plate_type_remove,
        name="admin-plate-type-remove",
    ),
]
