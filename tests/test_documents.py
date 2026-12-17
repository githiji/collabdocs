import json
import re

import pytest
from django.test import Client
from django.urls import reverse

from documents.models import Document


@pytest.mark.django_db
def test_unauthenticated_requests_redirect_to_login(client, document):
    protected_gets = [
        reverse("documents:list"),
        reverse("documents:create"),
        reverse("documents:detail", args=[document.pk]),
        reverse("documents:rename", args=[document.pk]),
        reverse("documents:delete", args=[document.pk]),
    ]
    for url in protected_gets:
        resp = client.get(url)
        assert resp.status_code == 302
        assert reverse("accounts:login") in resp.url

    protected_posts = [
        reverse("documents:create"),
        reverse("documents:rename", args=[document.pk]),
        reverse("documents:delete", args=[document.pk]),
        reverse("documents:update_content", args=[document.pk]),
    ]
    for url in protected_posts:
        resp = client.post(url, {"title": "Attempt"})
        assert resp.status_code == 302
        assert reverse("accounts:login") in resp.url


@pytest.mark.django_db
def test_document_creation_and_ownership_not_spoofable(client, user, other_user):
    client.force_login(user)

    get_resp = client.get(reverse("documents:create"))
    assert get_resp.status_code == 200

    post_resp = client.post(
        reverse("documents:create"),
        {
            "title": "Design Notes",
            # Attempt to spoof owner in POST payload; must be ignored.
            "owner": other_user.pk,
        },
    )
    assert post_resp.status_code == 302

    created = Document.objects.get(title="Design Notes")
    assert created.owner == user
    assert created.content == {}
    assert str(created) == "Design Notes (alice)"
    assert post_resp.url == reverse("documents:detail", args=[created.pk])


@pytest.mark.django_db
def test_document_create_rejects_blank_title(client, user):
    client.force_login(user)
    resp = client.post(reverse("documents:create"), {"title": "   "})
    assert resp.status_code == 400
    assert Document.objects.count() == 0


@pytest.mark.django_db
def test_document_list_shows_only_owned_documents_and_empty_state(
    client, user, other_user, document
):
    Document.objects.create(title="Bob Private Doc", owner=other_user)

    client.force_login(user)
    resp = client.get(reverse("documents:list"))
    assert resp.status_code == 200
    assert b"Initial Spec" in resp.content
    assert b"Bob Private Doc" not in resp.content

    document.delete()
    empty_resp = client.get(reverse("documents:list"))
    assert empty_resp.status_code == 200
    assert b"No documents yet" in empty_resp.content


@pytest.mark.django_db
def test_document_persistence_and_content_updates(client, user, document):
    client.force_login(user)

    detail_resp = client.get(reverse("documents:detail", args=[document.pk]))
    assert detail_resp.status_code == 200
    assert b"Initial Spec" in detail_resp.content

    new_delta = {"ops": [{"insert": "Updated via form\n"}]}
    form_resp = client.post(
        reverse("documents:update_content", args=[document.pk]),
        {"content": json.dumps(new_delta)},
    )
    assert form_resp.status_code == 302
    document.refresh_from_db()
    assert document.content == new_delta

    json_delta = {"ops": [{"insert": "Updated via JSON\n"}]}
    json_resp = client.post(
        reverse("documents:update_content", args=[document.pk]),
        data=json.dumps({"content": json_delta}),
        content_type="application/json",
    )
    assert json_resp.status_code == 200
    assert json_resp.json()["status"] == "saved"
    document.refresh_from_db()
    assert document.content == json_delta

    bad_json_resp = client.post(
        reverse("documents:update_content", args=[document.pk]),
        data="not-json",
        content_type="application/json",
    )
    assert bad_json_resp.status_code == 400

    non_dict_resp = client.post(
        reverse("documents:update_content", args=[document.pk]),
        {"content": '["list", "not", "allowed"]'},
    )
    assert non_dict_resp.status_code == 400
    document.refresh_from_db()
    assert document.content == json_delta


@pytest.mark.django_db
def test_document_renaming(client, user, document):
    client.force_login(user)

    get_resp = client.get(reverse("documents:rename", args=[document.pk]))
    assert get_resp.status_code == 200

    bad_resp = client.post(
        reverse("documents:rename", args=[document.pk]),
        {"title": "   "},
    )
    assert bad_resp.status_code == 400
    document.refresh_from_db()
    assert document.title == "Initial Spec"

    post_resp = client.post(
        reverse("documents:rename", args=[document.pk]),
        {"title": "Renamed Spec"},
    )
    assert post_resp.status_code == 302
    assert post_resp.url == reverse("documents:detail", args=[document.pk])
    document.refresh_from_db()
    assert document.title == "Renamed Spec"


@pytest.mark.django_db
def test_document_deletion(client, user, document):
    client.force_login(user)

    confirm_resp = client.get(reverse("documents:delete", args=[document.pk]))
    assert confirm_resp.status_code == 200
    assert Document.objects.filter(pk=document.pk).exists()

    delete_resp = client.post(reverse("documents:delete", args=[document.pk]))
    assert delete_resp.status_code == 302
    assert delete_resp.url == reverse("documents:list")
    assert not Document.objects.filter(pk=document.pk).exists()


@pytest.mark.django_db
def test_other_user_cannot_access_edit_rename_or_delete_document(
    client, other_user, document
):
    client.force_login(other_user)

    assert client.get(reverse("documents:detail", args=[document.pk])).status_code == 403
    assert client.get(reverse("documents:rename", args=[document.pk])).status_code == 403
    assert (
        client.post(
            reverse("documents:rename", args=[document.pk]),
            {"title": "Hijacked"},
        ).status_code
        == 403
    )
    assert client.get(reverse("documents:delete", args=[document.pk])).status_code == 403
    assert client.post(reverse("documents:delete", args=[document.pk])).status_code == 403
    assert (
        client.post(
            reverse("documents:update_content", args=[document.pk]),
            {"content": '{"ops": [{"insert": "Hijacked"}]}'},
        ).status_code
        == 403
    )

    document.refresh_from_db()
    assert document.title == "Initial Spec"
    assert document.content == {"ops": [{"insert": "Hello CollabDocs\n"}]}


def _extract_initial_delta(html: str) -> dict:
    match = re.search(
        r'<script id="document-initial-content" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    return json.loads(match.group(1))


@pytest.mark.django_db
def test_editor_loads_empty_and_formatted_quill_delta_safely(client, user):
    client.force_login(user)

    empty_doc = Document.objects.create(title="Empty Doc", owner=user)
    empty_resp = client.get(reverse("documents:detail", args=[empty_doc.pk]))
    assert empty_resp.status_code == 200
    assert b"quill@2.0.3" in empty_resp.content
    assert b"editor.js" in empty_resp.content
    assert _extract_initial_delta(empty_resp.content.decode("utf-8")) == {}

    formatted_delta = {
        "ops": [
            {"insert": "Heading"},
            {"insert": "\n", "attributes": {"header": 1}},
            {"insert": "Bold", "attributes": {"bold": True}},
            {"insert": " and "},
            {"insert": "Link", "attributes": {"link": "https://example.com"}},
            {"insert": "<script>alert(1)</script>\n"},
        ]
    }
    rich_doc = Document.objects.create(
        title="Rich Doc",
        content=formatted_delta,
        owner=user,
    )
    rich_resp = client.get(reverse("documents:detail", args=[rich_doc.pk]))
    assert rich_resp.status_code == 200
    html = rich_resp.content.decode("utf-8")
    # Untrusted HTML inside Delta text must never be rendered unescaped in the page.
    assert "<script>alert(1)</script>" not in html
    assert _extract_initial_delta(html) == formatted_delta


@pytest.mark.django_db
def test_save_quill_delta_preserves_formatting_title_and_owner(
    client, user, other_user, document
):
    client.force_login(user)

    rich_delta = {
        "ops": [
            {"insert": "Project Overview"},
            {"insert": "\n", "attributes": {"header": 2, "align": "center"}},
            {
                "insert": "Styled text",
                "attributes": {"bold": True, "italic": True, "underline": True, "size": "large"},
            },
            {"insert": "\n"},
            {"insert": "Quoted item"},
            {"insert": "\n", "attributes": {"blockquote": True}},
            {"insert": "First item"},
            {"insert": "\n", "attributes": {"list": "ordered"}},
            {"insert": "Bullet item"},
            {"insert": "\n", "attributes": {"list": "bullet"}},
            {"insert": "Docs link", "attributes": {"link": "https://docs.example.com"}},
            {"insert": "\n"},
        ]
    }

    resp = client.post(
        reverse("documents:update_content", args=[document.pk]),
        data=json.dumps(
            {
                "content": rich_delta,
                "owner": other_user.pk,
                "title": "Spoofed Title",
            }
        ),
        content_type="application/json",
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "saved"

    document.refresh_from_db()
    assert document.content == rich_delta
    assert document.owner == user
    assert document.title == "Initial Spec"

    reopened = client.get(reverse("documents:detail", args=[document.pk]))
    assert reopened.status_code == 200
    assert _extract_initial_delta(reopened.content.decode("utf-8")) == rich_delta


@pytest.mark.django_db
@pytest.mark.parametrize(
    "malformed_payload",
    [
        {},
        {"foo": "bar"},
        {"content": {}},
        {"content": {"ops": "not-a-list"}},
        {"content": {"ops": [123]}},
        {"content": {"ops": [{"attributes": {"bold": True}}]}},
        {"content": {"ops": [{"insert": 42}]}},
        {"content": {"ops": [{"insert": "text", "attributes": "invalid"}]}},
        {"content": {"ops": [{"insert": "text", "unexpected": True}]}},
    ],
)
def test_rejects_malformed_quill_delta_payloads(client, user, document, malformed_payload):
    client.force_login(user)
    original_content = document.content

    resp = client.post(
        reverse("documents:update_content", args=[document.pk]),
        data=json.dumps(malformed_payload),
        content_type="application/json",
    )
    assert resp.status_code == 400
    assert "error" in resp.json()

    document.refresh_from_db()
    assert document.content == original_content


@pytest.mark.django_db
def test_csrf_required_for_json_save(user, document):
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(user)

    resp = csrf_client.post(
        reverse("documents:update_content", args=[document.pk]),
        data=json.dumps({"content": {"ops": [{"insert": "No CSRF\n"}]}}),
        content_type="application/json",
    )
    assert resp.status_code == 403
    document.refresh_from_db()
    assert document.content == {"ops": [{"insert": "Hello CollabDocs\n"}]}


@pytest.mark.django_db
def test_unauthenticated_and_cross_user_json_saves_rejected(
    client, other_user, document
):
    anon_resp = client.post(
        reverse("documents:update_content", args=[document.pk]),
        data=json.dumps({"content": {"ops": [{"insert": "Anon\n"}]}}),
        content_type="application/json",
    )
    assert anon_resp.status_code == 302

    client.force_login(other_user)
    other_resp = client.post(
        reverse("documents:update_content", args=[document.pk]),
        data=json.dumps({"content": {"ops": [{"insert": "Bob\n"}]}}),
        content_type="application/json",
    )
    assert other_resp.status_code == 403

    document.refresh_from_db()
    assert document.content == {"ops": [{"insert": "Hello CollabDocs\n"}]}
