"""padword URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/3.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, include
from django.views.generic import RedirectView
from web.views import ServiceWorker
from padword.views import preview_server_error
from guest.short_link_views import guest_access_short


urlpatterns = [
    path('', RedirectView.as_view(pattern_name='projects')),
    # Keep the former route so links already shared with guests keep working.
    path('a/<str:code>/', guest_access_short, name='guest-access-short'),
    path('web/', include('web.urls')),
    path('admin/', admin.site.urls),
    path('guest/', include('guest.urls')),
    path('contents/', include('contents.urls')),
    path('bookings/', include('bookings.urls')),
    path('user_remote/', include('user_remote.urls')),
    path('sensibo/', include('sensibo.urls'), name="sensibo"),
    path('connector/', include('connector.urls'), name="connector"),
    path('vehicle-access/', include('vehicle_access.urls')),
    path('pos/', include('pos.urls')),
    path('rest-api/', include('rest_api.urls'), name="rest_api"),
    path('lock-operations/', include('lock_operations.urls')),
#    path('chat/', include('chat.urls')),

    path('accounts/login/<slug:chk>/', auth_views.LoginView.as_view(template_name='login.html'), name='auth_login'),
    path('accounts/login/', auth_views.LoginView.as_view(template_name='login.html'), name='auth_login'),
    path('logout/', auth_views.LogoutView.as_view(next_page='/web/thanks/'), name='auth_logout'),
    path('pwa/', include('project_pwa.public_urls')),
    path('pwa/', include('guestpwa.urls')),
    path('sw.js', ServiceWorker, name="sw"),
    path('serviceworker.js', ServiceWorker, name="serviceworker"),
    path("i18n/", include("django.conf.urls.i18n")),
    path('_preview/error-500/', preview_server_error, name='preview-error-500'),
    # The project slug is descriptive; the random code remains the credential
    # that identifies the link.  This also keeps links valid after a rename.
    path(
        '<slug:project_slug>/<str:code>/',
        guest_access_short,
        name='guest-access-short-project',
    ),
]

from django.conf import settings
from django.conf.urls.static import static
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
