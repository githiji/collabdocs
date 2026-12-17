from django.urls import path

from . import views

app_name = "documents"

urlpatterns = [
    path("", views.document_list, name="list"),
    path("create/", views.document_create, name="create"),
    path("<int:pk>/", views.document_detail, name="detail"),
    path("<int:pk>/rename/", views.document_rename, name="rename"),
    path("<int:pk>/delete/", views.document_delete, name="delete"),
    path("<int:pk>/update/", views.document_update_content, name="update_content"),
    path("<int:pk>/shares/", views.document_share, name="share"),
    path(
        "<int:pk>/shares/<int:share_id>/permission/",
        views.document_share_permission,
        name="share_permission",
    ),
    path(
        "<int:pk>/shares/<int:share_id>/revoke/",
        views.document_share_revoke,
        name="share_revoke",
    ),
    path(
        "<int:pk>/attachments/upload/",
        views.attachment_upload,
        name="attachment_upload",
    ),
    path(
        "<int:pk>/attachments/<int:attachment_id>/download/",
        views.attachment_download,
        name="attachment_download",
    ),
    path(
        "<int:pk>/attachments/<int:attachment_id>/delete/",
        views.attachment_delete,
        name="attachment_delete",
    ),
]
