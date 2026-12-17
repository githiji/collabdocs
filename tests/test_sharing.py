import json

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from documents.models import DocumentAttachment, DocumentShare


@pytest.fixture(autouse=True)
def temporary_media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _share_url(document):
    return reverse("documents:share", args=[document.pk])


def _share_permission_url(document, share):
    return reverse(
        "documents:share_permission",
        args=[document.pk, share.pk],
    )


def _share_revoke_url(document, share):
    return reverse("documents:share_revoke", args=[document.pk, share.pk])


@pytest.mark.django_db
def test_owner_shares_with_registered_user_and_owner_remains_owner(
    client, user, other_user, document
):
    client.force_login(user)

    response = client.post(
        _share_url(document),
        {
            "email": other_user.email,
            "permission": "editor",
            "owner": other_user.pk,
        },
    )

    assert response.status_code == 302
    share = DocumentShare.objects.get(document=document, shared_with=other_user)
    assert share.permission == DocumentShare.Permission.EDITOR
    document.refresh_from_db()
    assert document.owner == user


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("email", "expected_error"),
    [
        ("missing@example.com", b"No registered user"),
        ("not-an-email", b"Enter a valid email address"),
    ],
)
def test_share_rejects_unknown_or_invalid_email(
    client, user, document, email, expected_error
):
    client.force_login(user)
    response = client.post(
        _share_url(document),
        {"email": email, "permission": "viewer"},
    )
    assert response.status_code == 400
    assert expected_error in response.content
    assert DocumentShare.objects.count() == 0


@pytest.mark.django_db
def test_share_rejects_self_and_duplicate_recipients(client, user, other_user, document):
    client.force_login(user)
    self_response = client.post(
        _share_url(document),
        {"email": user.email, "permission": "viewer"},
    )
    assert self_response.status_code == 400
    assert b"cannot share a document with yourself" in self_response.content

    DocumentShare.objects.create(
        document=document,
        shared_with=other_user,
        permission=DocumentShare.Permission.VIEWER,
    )
    duplicate_response = client.post(
        _share_url(document),
        {"email": other_user.email, "permission": "editor"},
    )
    assert duplicate_response.status_code == 400
    assert b"already shared" in duplicate_response.content
    assert DocumentShare.objects.filter(document=document).count() == 1


@pytest.mark.django_db
def test_model_rejects_self_share(user, document):
    with pytest.raises(ValidationError):
        DocumentShare.objects.create(document=document, shared_with=user)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("initial", "updated"),
    [
        (DocumentShare.Permission.VIEWER, DocumentShare.Permission.EDITOR),
        (DocumentShare.Permission.EDITOR, DocumentShare.Permission.VIEWER),
    ],
)
def test_owner_changes_share_permission(client, user, other_user, document, initial, updated):
    share = DocumentShare.objects.create(
        document=document,
        shared_with=other_user,
        permission=initial,
    )
    client.force_login(user)
    response = client.post(
        _share_permission_url(document, share),
        {"permission": updated},
    )
    assert response.status_code == 302
    share.refresh_from_db()
    assert share.permission == updated


@pytest.mark.django_db
def test_owner_revocation_immediately_removes_document_and_attachment_access(
    client, user, other_user, document
):
    share = DocumentShare.objects.create(document=document, shared_with=other_user)
    attachment = DocumentAttachment.objects.create(
        document=document,
        file=SimpleUploadedFile("shared.txt", b"shared content"),
        original_filename="shared.txt",
        file_size=14,
        uploaded_by=user,
    )

    owner_client = client
    owner_client.force_login(user)
    assert owner_client.post(_share_revoke_url(document, share)).status_code == 302
    assert not DocumentShare.objects.filter(pk=share.pk).exists()

    recipient_client = type(client)()
    recipient_client.force_login(other_user)
    assert recipient_client.get(reverse("documents:detail", args=[document.pk])).status_code == 403
    assert recipient_client.get(
        reverse("documents:attachment_download", args=[document.pk, attachment.pk])
    ).status_code == 403


@pytest.mark.django_db
def test_viewer_can_read_and_download_but_cannot_edit_or_manage_attachments(
    client, user, other_user, document
):
    share = DocumentShare.objects.create(
        document=document,
        shared_with=other_user,
        permission=DocumentShare.Permission.VIEWER,
    )
    attachment = DocumentAttachment.objects.create(
        document=document,
        file=SimpleUploadedFile("view.txt", b"viewable"),
        original_filename="view.txt",
        file_size=8,
        uploaded_by=user,
    )
    client.force_login(other_user)

    detail = client.get(reverse("documents:detail", args=[document.pk]))
    assert detail.status_code == 200
    assert b"Viewer" in detail.content
    assert b"data-read-only=\"true\"" in detail.content
    assert b'id="save-button"' not in detail.content
    assert b"sharing-heading" not in detail.content
    assert reverse("documents:attachment_upload", args=[document.pk]).encode() not in detail.content
    assert reverse(
        "documents:attachment_delete", args=[document.pk, attachment.pk]
    ).encode() not in detail.content

    update = client.post(
        reverse("documents:update_content", args=[document.pk]),
        data=json.dumps({"content": {"ops": [{"insert": "unauthorized edit"}]}}),
        content_type="application/json",
    )
    assert update.status_code == 403
    document.refresh_from_db()
    assert document.content == {"ops": [{"insert": "Hello CollabDocs\n"}]}

    assert client.post(
        reverse("documents:attachment_upload", args=[document.pk]),
        {"file": SimpleUploadedFile("new.txt", b"new")},
    ).status_code == 403
    assert client.post(
        reverse("documents:attachment_delete", args=[document.pk, attachment.pk])
    ).status_code == 403
    assert client.post(
        reverse("documents:rename", args=[document.pk]),
        {"title": "Viewer rename"},
    ).status_code == 403
    assert client.post(reverse("documents:delete", args=[document.pk])).status_code == 403
    download = client.get(
        reverse("documents:attachment_download", args=[document.pk, attachment.pk])
    )
    assert download.status_code == 200
    assert b"".join(download.streaming_content) == b"viewable"
    assert DocumentShare.objects.filter(pk=share.pk).exists()


@pytest.mark.django_db
def test_editor_can_edit_rename_and_manage_attachments_but_not_share_or_delete(
    client, user, other_user, document
):
    DocumentShare.objects.create(
        document=document,
        shared_with=other_user,
        permission=DocumentShare.Permission.EDITOR,
    )
    client.force_login(other_user)

    detail = client.get(reverse("documents:detail", args=[document.pk]))
    assert detail.status_code == 200
    assert b"Editor" in detail.content
    assert b"sharing-heading" not in detail.content
    assert reverse("documents:attachment_upload", args=[document.pk]).encode() in detail.content

    rename = client.post(
        reverse("documents:rename", args=[document.pk]),
        {"title": "Editor renamed"},
    )
    assert rename.status_code == 302
    document.refresh_from_db()
    assert document.title == "Editor renamed"

    content = client.post(
        reverse("documents:update_content", args=[document.pk]),
        data=json.dumps({"content": {"ops": [{"insert": "editor edit\n"}]}}),
        content_type="application/json",
    )
    assert content.status_code == 200

    upload = client.post(
        reverse("documents:attachment_upload", args=[document.pk]),
        {"file": SimpleUploadedFile("editor.txt", b"editor file")},
    )
    assert upload.status_code == 302
    attachment = DocumentAttachment.objects.get(document=document)
    assert client.post(
        reverse("documents:attachment_delete", args=[document.pk, attachment.pk])
    ).status_code == 302
    assert not DocumentAttachment.objects.filter(pk=attachment.pk).exists()

    assert client.get(reverse("documents:delete", args=[document.pk])).status_code == 403
    assert client.post(reverse("documents:delete", args=[document.pk])).status_code == 403
    assert client.post(
        _share_url(document),
        {"email": user.email, "permission": "viewer"},
    ).status_code == 403
    assert client.get(reverse("documents:detail", args=[document.pk])).status_code == 200


@pytest.mark.django_db
def test_dashboard_separates_owned_and_shared_documents(client, user, other_user, document):
    shared_document = type(document).objects.create(title="Shared only", owner=other_user)
    DocumentShare.objects.create(document=shared_document, shared_with=user)
    client.force_login(user)

    response = client.get(reverse("documents:list"))
    assert response.status_code == 200
    html = response.content.decode()
    assert html.index("My Documents") < html.index("Shared With Me")
    owned_section, shared_section = html.split("Shared With Me", maxsplit=1)
    assert "Initial Spec" in owned_section
    assert "Initial Spec" not in shared_section
    assert "Shared only" not in owned_section
    assert "Shared only" in shared_section
    assert "bob" in html
    assert "Viewer" in html


@pytest.mark.django_db
def test_nonrecipient_cannot_access_shared_document_or_guessed_attachment(
    client, user, other_user, document, django_user_model
):
    outsider = django_user_model.objects.create_user(
        username="outsider",
        email="outsider@example.com",
        password="strong-password-123",
    )
    attachment = DocumentAttachment.objects.create(
        document=document,
        file=SimpleUploadedFile("secret.txt", b"secret"),
        original_filename="secret.txt",
        file_size=6,
        uploaded_by=user,
    )
    DocumentShare.objects.create(document=document, shared_with=other_user)
    client.force_login(outsider)

    assert client.get(reverse("documents:detail", args=[document.pk])).status_code == 403
    assert client.get(
        reverse("documents:attachment_download", args=[document.pk, attachment.pk])
    ).status_code == 403


@pytest.mark.django_db
def test_only_owner_can_manage_shares_and_unauthenticated_share_is_protected(
    client, user, other_user, document
):
    share = DocumentShare.objects.create(document=document, shared_with=other_user)
    assert client.post(
        _share_url(document),
        {"email": other_user.email, "permission": "editor"},
    ).status_code == 302
    assert client.post(_share_revoke_url(document, share)).status_code == 302

    client.force_login(other_user)
    assert client.post(
        _share_permission_url(document, share),
        {"permission": "editor"},
    ).status_code == 403
    assert client.post(_share_revoke_url(document, share)).status_code == 403
    assert client.post(
        _share_url(document),
        {"email": user.email, "permission": "viewer"},
    ).status_code == 403


@pytest.mark.django_db
def test_share_state_change_requires_csrf(client, user, other_user, document):
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(user)

    response = csrf_client.post(
        _share_url(document),
        {"email": other_user.email, "permission": "viewer"},
    )

    assert response.status_code == 403
    assert not DocumentShare.objects.filter(
        document=document,
        shared_with=other_user,
    ).exists()
