from django.urls import include, path
from rest_framework import routers
from rest_framework.authtoken import views as views_token
from . import views
from .openapi_views import (
    AdminLockSchemaView,
    AdminLockSwaggerView,
    AdminSchemaView,
    AdminSwaggerView,
)
from .custom_auth import CustomAuthToken

router = routers.DefaultRouter()
router.register(r'guest', views.GuestViewSet)
router.register(r'locks', views.LockViewSet)
router.register(r'rooms', views.RoomViewSet)
router.register(r'air', views.SensiboViewSet, basename='air')
router.register(r'tickets', views.TicketViewSet, basename='tickets')
router.register(r'depositboxes', views.DepositBoxViewSet, basename='depositbox')
router.register(r'guestcars', views.GuestCarViewSet, basename='guestcars')
router.register(r'vehicle-plates', views.VehiclePlateViewSet, basename='vehicle-plates')
router.register(r'access', views.AccessZoneViewSet, basename='access')

# Dedicated routers are used only to generate focused OpenAPI schemas.  The
# main router above remains the single source for the live API routes.
lock_schema_router = routers.DefaultRouter()
lock_schema_router.register(r'locks', views.LockViewSet)

rest_schema_router = routers.DefaultRouter()
rest_schema_router.register(r'guest', views.GuestViewSet)
rest_schema_router.register(r'rooms', views.RoomViewSet)
rest_schema_router.register(r'air', views.SensiboViewSet, basename='air')
rest_schema_router.register(r'tickets', views.TicketViewSet, basename='tickets')
rest_schema_router.register(r'depositboxes', views.DepositBoxViewSet, basename='depositbox')
rest_schema_router.register(r'guestcars', views.GuestCarViewSet, basename='guestcars')
rest_schema_router.register(r'vehicle-plates', views.VehiclePlateViewSet, basename='vehicle-plates')
rest_schema_router.register(r'access', views.AccessZoneViewSet, basename='access')

lock_schema_patterns = [path('rest-api/', include(lock_schema_router.urls))]
rest_schema_patterns = [path('rest-api/', include(rest_schema_router.urls))]

# Wire up our API using automatic URL routing.
# Additionally, we include login URLs for the browsable API.
urlpatterns = [
    path('schema/', AdminSchemaView.as_view(patterns=rest_schema_patterns), name='openapi-schema'),
    path('docs/', AdminSwaggerView.as_view(url_name='openapi-schema'), name='swagger-ui'),
    path('schema/locks/', AdminLockSchemaView.as_view(patterns=lock_schema_patterns), name='locks-openapi-schema'),
    path('docs/locks/', AdminLockSwaggerView.as_view(url_name='locks-openapi-schema'), name='locks-swagger-ui'),
    path('', include(router.urls)),
    path('api-auth/', include('rest_framework.urls', namespace='rest_framework')),
    path('api-token-auth/', CustomAuthToken.as_view())
    #path('api-token-auth/', views_token.obtain_auth_token)
]
