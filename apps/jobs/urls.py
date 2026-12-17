from django.urls import path

from apps.jobs import views

app_name = "jobs"

urlpatterns = [
    path("", views.job_list, name="list"),
    path("calendar/", views.job_calendar, name="calendar"),
    path("new/", views.job_create, name="create"),
    path("<int:pk>/", views.job_detail, name="detail"),
    path("<int:pk>/edit/", views.job_edit, name="edit"),
    path("<int:pk>/reschedule/", views.job_reschedule, name="reschedule"),
    path("<int:pk>/module-details/", views.job_module_details, name="module_details"),
    path("<int:pk>/status/", views.job_status_action, name="status_action"),
    path("<int:pk>/attachments/", views.job_attachment_add, name="attachment_add"),
    path(
        "<int:pk>/attachments/<int:attachment_pk>/",
        views.job_attachment_download,
        name="attachment_download",
    ),
    path("<int:pk>/parts/", views.job_part_add, name="part_add"),
    path("<int:pk>/tasks/", views.job_task_add, name="task_add"),
    path("<int:pk>/tasks/<int:task_pk>/toggle/", views.job_task_toggle, name="task_toggle"),
    path("customer/<int:customer_pk>/", views.customer_history, name="customer_history"),
]
