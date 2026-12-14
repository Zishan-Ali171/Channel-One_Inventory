from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("stock/", views.daily_summary, name="summary"),
    path("documents/", views.document_list, name="documents"),
    path("documents/new/<str:doc_type>/", views.document_create, name="create"),
    path("documents/<int:pk>/", views.document_detail, name="document"),
    path("documents/<int:pk>/header/", views.document_header, name="header"),
    path("documents/<int:pk>/lines/add/", views.line_add, name="line_add"),
    path("documents/<int:pk>/lines/paste/", views.line_paste, name="line_paste"),
    path("documents/<int:pk>/lines/returns/", views.line_returns, name="line_returns"),
    path("documents/<int:pk>/lines/<int:line_id>/remove/", views.line_remove, name="line_remove"),
    path("documents/<int:pk>/review/", views.document_review, name="review"),
    path("documents/<int:pk>/post/", views.document_post, name="post"),
    path("documents/<int:pk>/submit/", views.document_submit, name="submit"),
    path("documents/<int:pk>/cancel/", views.document_cancel, name="cancel"),
    path("documents/<int:pk>/reverse/", views.document_reverse, name="reverse"),
    path("documents/<int:pk>/approve/", views.document_approve, name="approve"),
    path("documents/<int:pk>/reject/", views.document_reject, name="reject"),
    path("documents/<int:pk>/print/", views.document_print, name="print"),
    path("documents/<int:pk>/attachments/", views.attachment_add, name="attach"),
    path("attachments/<int:att_id>/", views.attachment_download, name="attachment"),
    path("api/search/", views.api_search, name="api_search"),
    path("api/options/", views.api_options, name="api_options"),
    path("items/<int:pk>/", views.item_detail, name="item"),
    path("units/<int:pk>/", views.unit_detail, name="unit"),
    path("holders/<int:pk>/", views.person_detail, name="person"),
    path("overdue/", views.overdue, name="overdue"),
    path("cards/", views.card_board, name="cards"),
    path("cards/<int:unit_id>/issue/", views.card_issue, name="card_issue"),
    path("cards/<int:unit_id>/return/", views.card_return, name="card_return"),
    path("counts/", views.count_list, name="counts"),
    path("counts/new/", views.count_open, name="count_open"),
    path("counts/<int:pk>/", views.count_detail, name="count"),
    path("approvals/", views.approvals_inbox, name="approvals"),
]
