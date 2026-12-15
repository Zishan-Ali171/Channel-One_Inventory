from django.urls import path

from . import views

app_name = "approvals"

urlpatterns = [
    path("switches/", views.switches, name="switches"),
    path("switches/set/", views.switch_set, name="switch_set"),
]
