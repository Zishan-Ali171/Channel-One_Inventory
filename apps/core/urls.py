from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("session/ping/", views.session_ping, name="session_ping"),
]
