from django.urls import path

from apps.finance import views

app_name = "finance"

urlpatterns = [
    path("quotations/", views.quotation_list, name="quotation_list"),
    path("quotations/new/", views.quotation_create, name="quotation_create"),
    path("quotations/<int:pk>/", views.quotation_detail, name="quotation_detail"),
    path("quotations/<int:pk>/edit/", views.quotation_edit, name="quotation_edit"),
    path(
        "quotations/<int:pk>/status/<str:status>/",
        views.quotation_status,
        name="quotation_status",
    ),
]
