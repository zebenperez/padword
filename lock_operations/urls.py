from django.urls import path

from . import views


urlpatterns = [
    path('', views.dashboard, name='lock-operations-dashboard'),
    path('synchronize/', views.synchronize, name='lock-operations-synchronize'),
]
