from django.urls import path

from apps.followups import views

app_name = "followups"

urlpatterns = [
    path("", views.followup_list, name="list"),
    path("new/", views.followup_create, name="create"),
    path("<int:pk>/complete/", views.followup_complete, name="complete"),
    path("<int:pk>/skip/", views.followup_skip, name="skip"),
    path("contacts/new/", views.contact_log_create, name="contact_create"),
    path("complaints/", views.complaint_list, name="complaint_list"),
    path("complaints/new/", views.complaint_create, name="complaint_create"),
    path("complaints/<int:pk>/", views.complaint_detail, name="complaint_detail"),
    path("feedback/new/", views.feedback_create, name="feedback_create"),
]
