from django.contrib import admin
from django.urls import include, path
from django.utils.translation import gettext_lazy as _

from apps.core import pwa
from apps.jobs import views as job_views

admin.site.site_header = _("TimeFix administration")
admin.site.site_title = _("TimeFix admin")
admin.site.index_title = _("Operations")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", job_views.dashboard, name="dashboard"),
    path("", include("apps.core.urls")),
    path("customers/", include("apps.customers.urls")),
    path("jobs/", include("apps.jobs.urls")),
    path("finance/", include("apps.finance.urls")),
    path("equipment/", include("apps.equipment.urls")),
    path("followups/", include("apps.followups.urls")),
    path("maintenance/", include("apps.maintenance.urls")),
    path("reports/", include("apps.reports.urls")),
    path("settings/services/", include("apps.catalog.urls")),
    path("manifest.webmanifest", pwa.manifest, name="manifest"),
    path("sw.js", pwa.service_worker, name="service_worker"),
]

handler400 = "apps.core.views.bad_request"
handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.page_not_found"
handler500 = "apps.core.views.server_error"
