from django.urls import path

from . import views

app_name = "legacy"

urlpatterns = [
    path("", views.history, name="history"),
    path("<int:pk>/", views.history_record, name="record"),
    path("daily-sheets/", views.snapshots, name="snapshots"),
    path("daily-sheets/<int:pk>/", views.snapshot, name="snapshot"),
]
