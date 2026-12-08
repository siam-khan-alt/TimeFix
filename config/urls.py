from django.contrib import admin
from django.urls import path
from django.utils.translation import gettext_lazy as _

from apps.core import views

admin.site.site_header = _("TimeFix administration")
admin.site.site_title = _("TimeFix admin")
admin.site.index_title = _("Operations")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz", views.healthz, name="healthz"),
    path("", views.home, name="home"),
]

handler400 = "apps.core.views.bad_request"
handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.page_not_found"
handler500 = "apps.core.views.server_error"
