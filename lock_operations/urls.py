from django.urls import path

from . import views


urlpatterns = [
    path('', views.dashboard, name='lock-operations-dashboard'),
    path('incidents/<int:incident_id>/read/', views.incident_read, name='lock-operations-incident-read'),
    path('synchronize/', views.synchronize, name='lock-operations-synchronize'),
]
