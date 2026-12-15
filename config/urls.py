from django.urls import include, path

urlpatterns = [
    path("", include("apps.core.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("audit/", include("apps.audit.urls")),
    path("inventory/", include("apps.inventory.urls")),
    path("data/", include("apps.masterdata.urls")),
    path("approvals/", include("apps.approvals.urls")),
    path("reports/", include("apps.reports.urls")),
    path("imports/", include("apps.imports.urls")),
    path("history/", include("apps.legacy.urls")),
    path("backups/", include("apps.backups.urls")),
]

handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.page_not_found"
handler500 = "apps.core.views.server_error"
