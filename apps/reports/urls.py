from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("", views.index, name="index"),
    path("memory-cards/", views.memory_cards, name="memory_cards"),
    path("<str:code>/", views.report, name="report"),
]
