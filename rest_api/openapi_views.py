from rest_framework.permissions import BasePermission

from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView


class IsAdminUser(BasePermission):
    """Allow API documentation only to Padword administrators."""

    message = "Solo los administradores pueden consultar la documentación de la API."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and (user.is_superuser or user.groups.filter(name="admins").exists())
        )


class AdminSchemaView(SpectacularAPIView):
    permission_classes = [IsAdminUser]


class AdminSwaggerView(SpectacularSwaggerView):
    permission_classes = [IsAdminUser]


class AdminLockSchemaView(AdminSchemaView):
    """Schema view restricted to LockViewSet endpoints."""


class AdminLockSwaggerView(AdminSwaggerView):
    """Swagger UI restricted to LockViewSet endpoints."""
