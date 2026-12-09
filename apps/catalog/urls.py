from django.urls import path

from apps.catalog import views

app_name = "catalog"

urlpatterns = [
    path("", views.service_settings, name="service_settings"),
    path("modules/<int:pk>/toggle/", views.module_toggle, name="module_toggle"),
    path("items/new/", views.item_create, name="item_create"),
    path("items/<int:pk>/edit/", views.item_edit, name="item_edit"),
    path("items/<int:pk>/toggle/", views.item_toggle, name="item_toggle"),
]
