from django.urls import path

from apps.reports import views

app_name = "reports"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("export/jobs.csv", views.export_jobs, name="export_jobs"),
    path("export/invoices.csv", views.export_invoices, name="export_invoices"),
    path("export/expenses.csv", views.export_expenses, name="export_expenses"),
    path("export/receivables.csv", views.export_receivables, name="export_receivables"),
]
