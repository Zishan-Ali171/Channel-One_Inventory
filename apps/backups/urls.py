from django.urls import path

from . import views

app_name = "backups"

# There is deliberately no download link: backup files never leave the server through the web.
urlpatterns = [
    path("", views.index, name="index"),
    path("run/", views.run_now, name="run"),
]
