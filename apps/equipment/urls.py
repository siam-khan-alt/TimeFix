from django.urls import path

from apps.equipment import views

app_name = "equipment"

urlpatterns = [
    path("", views.equipment_list, name="list"),
    path("new/", views.equipment_create, name="create"),
    path("<int:pk>/", views.equipment_detail, name="detail"),
    path("<int:pk>/edit/", views.equipment_edit, name="edit"),
    path("<int:pk>/assign/", views.equipment_assign, name="assign"),
    path("<int:pk>/retire/", views.equipment_retire, name="retire"),
    path(
        "<int:pk>/maintenance/new/",
        views.equipment_maintenance_create,
        name="maintenance_create",
    ),
]
