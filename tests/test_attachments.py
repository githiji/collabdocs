import io
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from documents.forms import MAX_ATTACHMENT_SIZE
from documents.models import Document, DocumentAttachment


def _make_valid_docx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("word/document.xml", "<w:document></w:document>")
    return buf.getvalue()


def _make_valid_xlsx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("xl/workbook.xml", "<workbook></workbook>")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def temp_media_root(settings, tmp_path):
    """Isolate uploaded attachment files inside a per-test temporary directory."""
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("filename", "payload", "browser_mime"),
    [
        ("../../report.pdf", b"%PDF-1.7\nHello PDF\n", "application/octet-stream"),
        ("spec.docx", _make_valid_docx_bytes(), "application/octet-stream"),
        ("budget.xlsx", _make_valid_xlsx_bytes(), "application/octet-stream"),
        ("metrics.csv", b"name,value\nalpha,10\n", "text/plain"),
        ("notes.txt", b"Plain UTF-8 notes.\n", "application/octet-stream"),
        ("diagram.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "image/png"),
        ("photo.jpg", b"\xff\xd8\xff\xe0JFIF", "image/jpeg"),
    ],
)
def test_successful_attachment_upload_sanitizes_name_and_path(
    client, user, document, temp_media_root, filename, payload, browser_mime
):
    client.force_login(user)
    upload = SimpleUploadedFile(filename, payload, content_type=browser_mime)

    resp = client.post(
        reverse("documents:attachment_upload", args=[document.pk]),
        {"file": upload},
    )
    assert resp.status_code == 302
    assert resp.url == reverse("documents:detail", args=[document.pk])

    attachment = DocumentAttachment.objects.get(document=document)
    assert attachment.uploaded_by == user
    assert attachment.file_size == len(payload)
    assert ".." not in attachment.original_filename
    assert "/" not in attachment.original_filename
    assert attachment.file.name.startswith("document_attachments/")
    assert attachment.file.storage.exists(attachment.file.name)
    assert str(attachment) == f"{attachment.original_filename} ({document.title})"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("malware.exe", b"MZ\x90\x00"),
        ("page.html", b"<!DOCTYPE html><html><body>hi</body></html>"),
        ("script.js", b"alert(1);"),
        ("fake.pdf", b"<html>not really a pdf</html>"),
        ("fake.txt", b"<!DOCTYPE html><script>alert(1)</script>"),
        ("fake.docx", b"not-a-zip-archive"),
        ("fake.png", b"NOTPNGDATA"),
    ],
)
def test_unsupported_or_spoofed_attachment_rejected(
    client, user, document, filename, payload
):
    client.force_login(user)
    upload = SimpleUploadedFile(filename, payload, content_type="application/octet-stream")

    resp = client.post(
        reverse("documents:attachment_upload", args=[document.pk]),
        {"file": upload},
    )
    assert resp.status_code == 400
    assert DocumentAttachment.objects.count() == 0


@pytest.mark.django_db
def test_oversized_attachment_rejected(client, user, document):
    client.force_login(user)
    oversized = b"%PDF-1.4\n" + (b"A" * (MAX_ATTACHMENT_SIZE + 1))
    upload = SimpleUploadedFile("huge.pdf", oversized, content_type="application/pdf")

    resp = client.post(
        reverse("documents:attachment_upload", args=[document.pk]),
        {"file": upload},
    )
    assert resp.status_code == 400
    assert b"10 MB" in resp.content
    assert DocumentAttachment.objects.count() == 0


@pytest.mark.django_db
def test_attachment_listing_and_download_and_private_media_blocked(
    client, user, document
):
    client.force_login(user)
    payload = b"%PDF-1.7\nConfidential content\n"
    upload = SimpleUploadedFile("confidential.pdf", payload, content_type="application/pdf")

    client.post(
        reverse("documents:attachment_upload", args=[document.pk]),
        {"file": upload},
    )
    attachment = DocumentAttachment.objects.get(document=document)

    detail_resp = client.get(reverse("documents:detail", args=[document.pk]))
    assert detail_resp.status_code == 200
    html = detail_resp.content.decode("utf-8")
    assert "confidential.pdf" in html
    assert reverse("documents:attachment_download", args=[document.pk, attachment.pk]) in html
    assert reverse("documents:attachment_delete", args=[document.pk, attachment.pk]) in html

    # Direct public media URL must not expose private attachments.
    direct_media_resp = client.get(f"/media/{attachment.file.name}")
    assert direct_media_resp.status_code == 404

    download_resp = client.get(
        reverse("documents:attachment_download", args=[document.pk, attachment.pk])
    )
    assert download_resp.status_code == 200
    assert download_resp["X-Content-Type-Options"] == "nosniff"
    assert "attachment;" in download_resp["Content-Disposition"]
    assert "confidential.pdf" in download_resp["Content-Disposition"]
    assert b"".join(download_resp.streaming_content) == payload


@pytest.mark.django_db
def test_attachment_deletion_removes_only_target_file(client, user, document):
    client.force_login(user)
    file_one = SimpleUploadedFile("one.txt", b"First file\n", content_type="text/plain")
    file_two = SimpleUploadedFile("two.txt", b"Second file\n", content_type="text/plain")

    client.post(reverse("documents:attachment_upload", args=[document.pk]), {"file": file_one})
    client.post(reverse("documents:attachment_upload", args=[document.pk]), {"file": file_two})

    att_one = DocumentAttachment.objects.get(original_filename="one.txt")
    att_two = DocumentAttachment.objects.get(original_filename="two.txt")
    path_one = att_one.file.name
    path_two = att_two.file.name

    assert att_one.file.storage.exists(path_one)
    assert att_two.file.storage.exists(path_two)

    del_resp = client.post(
        reverse("documents:attachment_delete", args=[document.pk, att_one.pk])
    )
    assert del_resp.status_code == 302
    assert not DocumentAttachment.objects.filter(pk=att_one.pk).exists()
    assert not att_two.file.storage.exists(path_one)
    # Unrelated stored file must remain untouched.
    assert att_two.file.storage.exists(path_two)


@pytest.mark.django_db
def test_unauthenticated_attachment_requests_redirect(client, user, document):
    attachment = DocumentAttachment.objects.create(
        document=document,
        file=SimpleUploadedFile("doc.txt", b"hello", content_type="text/plain"),
        original_filename="doc.txt",
        file_size=5,
        uploaded_by=user,
    )

    upload_resp = client.post(
        reverse("documents:attachment_upload", args=[document.pk]),
        {"file": SimpleUploadedFile("a.txt", b"x", content_type="text/plain")},
    )
    download_resp = client.get(
        reverse("documents:attachment_download", args=[document.pk, attachment.pk])
    )
    delete_resp = client.post(
        reverse("documents:attachment_delete", args=[document.pk, attachment.pk])
    )

    for resp in (upload_resp, download_resp, delete_resp):
        assert resp.status_code == 302
        assert reverse("accounts:login") in resp.url


@pytest.mark.django_db
def test_other_user_cannot_upload_download_or_delete_attachment(
    client, user, other_user, document
):
    attachment = DocumentAttachment.objects.create(
        document=document,
        file=SimpleUploadedFile("secret.txt", b"top secret", content_type="text/plain"),
        original_filename="secret.txt",
        file_size=10,
        uploaded_by=user,
    )
    other_doc = Document.objects.create(title="Bob Doc", owner=other_user)

    client.force_login(other_user)

    upload_resp = client.post(
        reverse("documents:attachment_upload", args=[document.pk]),
        {"file": SimpleUploadedFile("intrude.txt", b"nope", content_type="text/plain")},
    )
    assert upload_resp.status_code == 403
    assert DocumentAttachment.objects.filter(document=document).count() == 1

    download_resp = client.get(
        reverse("documents:attachment_download", args=[document.pk, attachment.pk])
    )
    assert download_resp.status_code == 403

    delete_resp = client.post(
        reverse("documents:attachment_delete", args=[document.pk, attachment.pk])
    )
    assert delete_resp.status_code == 403
    assert DocumentAttachment.objects.filter(pk=attachment.pk).exists()
    assert attachment.file.storage.exists(attachment.file.name)

    # Cross-document attachment ID tampering must also fail cleanly.
    cross_doc_download = client.get(
        reverse("documents:attachment_download", args=[other_doc.pk, attachment.pk])
    )
    assert cross_doc_download.status_code == 404


@pytest.mark.django_db
def test_missing_stored_file_handled_gracefully(client, user, document):
    attachment = DocumentAttachment.objects.create(
        document=document,
        file=SimpleUploadedFile("gone.txt", b"temporary", content_type="text/plain"),
        original_filename="gone.txt",
        file_size=9,
        uploaded_by=user,
    )
    attachment.file.storage.delete(attachment.file.name)

    client.force_login(user)
    resp = client.get(
        reverse("documents:attachment_download", args=[document.pk, attachment.pk])
    )
    assert resp.status_code == 404
