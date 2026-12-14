from django.urls import path

from . import views

app_name = "masterdata"

urlpatterns = [
    path("people/<int:pk>/left/", views.person_mark_left, name="person_left"),
    path("units/<int:pk>/edit/", views.unit_edit, name="unit_edit"),
    path("<str:kind>/", views.md_list, name="list"),
    path("<str:kind>/new/", views.md_form, name="create"),
    path("<str:kind>/<int:pk>/edit/", views.md_form, name="edit"),
    path("<str:kind>/<int:pk>/toggle/", views.md_toggle, name="toggle"),
]
