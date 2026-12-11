from django.urls import path
from . import views, desktop_login
from .settings_views import platform_settings
from .site_views import site_mode

urlpatterns = [
    path("session/", views.session), path("setup/", views.setup), path("login/", views.sign_in), path("logout/", views.sign_out),
    path("register/", views.register),
    path("desktop-login/", desktop_login.sign_in),
    path("users/", views.accounts), path("users/<int:user_id>/", views.account_update),
    path("password/", views.change_password), path("users/<int:user_id>/password/", views.reset_password),
    path("audit/", views.audit), path("health/", views.health), path("backup/", views.backup),
    path("backup/verify/", views.verify_backup),
    path("settings/", platform_settings),
    path("site-mode/", site_mode),
]
