from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("session/ping/", views.session_ping, name="session_ping"),
    path("system/health/", views.system_health, name="health"),
    path("system/health/run/<str:kind>/", views.system_check_run, name="health_run"),
]
