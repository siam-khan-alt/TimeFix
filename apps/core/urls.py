from django.urls import path

from apps.core import views

urlpatterns = [
    path("healthz", views.healthz, name="healthz"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("password/change/", views.PasswordChange.as_view(), name="password_change"),
    path("profile/", views.profile, name="profile"),
    path("settings/", views.business_settings, name="business_settings"),
    path("settings/employees/", views.employee_list, name="employee_list"),
    path("settings/employees/new/", views.employee_create, name="employee_create"),
    path("settings/employees/<int:pk>/edit/", views.employee_edit, name="employee_edit"),
    path("settings/users/", views.user_list, name="user_list"),
    path("settings/users/new/", views.user_create, name="user_create"),
    path(
        "settings/users/<int:pk>/password/",
        views.user_password_reset,
        name="user_password_reset",
    ),
    path("settings/audit/", views.audit_list, name="audit_list"),
    path("more/", views.more, name="more"),
    path("offline/", views.offline, name="offline"),
]
