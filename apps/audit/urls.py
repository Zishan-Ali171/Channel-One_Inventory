from django.urls import path

from . import views

app_name = "audit"

urlpatterns = [
    path("", views.audit_list, name="list"),
    path("export/", views.audit_export, name="export"),
    path("activity/", views.user_activity, name="activity"),
    path("<int:pk>/", views.audit_entry, name="entry"),
]
