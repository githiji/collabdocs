import json

import pytest
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse

from ai_assistant.services import openai_service
from ai_assistant.services.openai_service import AssistantTimeoutError
from documents.models import DocumentShare


def _url(action, document):
    return reverse(
        f"ai_assistant:{action}",
        args=[document.pk],
    )


def _post(client, action, document, payload=None):
    return client.post(
        _url(action, document),
        data=json.dumps(payload or {}),
        content_type="application/json",
    )


@pytest.mark.django_db
def test_unauthenticated_ai_requests_return_json_401(client, document):
    response = _post(client, "summarize", document)
    assert response.status_code == 401
    assert response.json() == {"ok": False, "error": "Authentication is required."}


@pytest.mark.django_db
def test_nonrecipient_cannot_use_assistant_for_another_users_document(
    client, other_user, document, monkeypatch
):
    from ai_assistant import views

    def should_not_run(_text):
        pytest.fail("Unauthorized document content was sent to an AI service.")

    monkeypatch.setattr(views, "summarize_text", should_not_run)
    client.force_login(other_user)
    response = _post(client, "summarize", document)
    assert response.status_code == 403


@pytest.mark.django_db
def test_viewer_can_use_read_operations_but_cannot_request_writing_suggestions(
    client, user, other_user, document, monkeypatch
):
    from ai_assistant import views

    monkeypatch.setattr(views, "summarize_text", lambda _text: "A summary.")
    monkeypatch.setattr(
        views,
        "answer_document_question",
        lambda _text, _question: "A document-grounded answer.",
    )
    monkeypatch.setattr(
        views,
        "extract_document_information",
        lambda _text: {"dates": []},
    )
    monkeypatch.setattr(
        views,
        "improve_text",
        lambda *_args: pytest.fail("Viewer writing improvement must be blocked."),
    )
    DocumentShare.objects.create(
        document=document,
        shared_with=other_user,
        permission=DocumentShare.Permission.VIEWER,
    )
    client.force_login(other_user)

    assert _post(client, "summarize", document).json()["data"]["summary"] == "A summary."
    assert _post(
        client,
        "ask",
        document,
        {"question": "What is this?"},
    ).json()["data"]["answer"] == "A document-grounded answer."
    assert _post(client, "extract", document).json()["data"]["extraction"] == {
        "dates": []
    }
    improve = _post(client, "improve", document, {"text": "Selected text"})
    assert improve.status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize("role", ["owner", "editor"])
def test_owner_and_editor_can_request_writing_suggestions(
    client, user, other_user, document, monkeypatch, role
):
    from ai_assistant import views

    monkeypatch.setattr(
        views,
        "improve_text",
        lambda text, style: f"{style}: {text}",
    )
    if role == "owner":
        client.force_login(user)
    else:
        DocumentShare.objects.create(
            document=document,
            shared_with=other_user,
            permission=DocumentShare.Permission.EDITOR,
        )
        client.force_login(other_user)

    response = _post(
        client,
        "improve",
        document,
        {"text": "Passage.", "style": "concise"},
    )
    assert response.status_code == 200
    assert response.json()["data"]["suggestion"] == "concise: Passage."


@pytest.mark.django_db
def test_ai_endpoints_validate_inputs_missing_key_and_provider_errors(
    client, user, document, monkeypatch
):
    from ai_assistant import views

    client.force_login(user)
    assert _post(client, "ask", document, {"question": ""}).status_code == 400
    assert _post(client, "improve", document, {"text": "a", "style": []}).status_code == 400
    assert _post(client, "calculate", document, {"expression": "1 / 0"}).status_code == 400

    monkeypatch.setattr(
        views,
        "summarize_text",
        openai_service.summarize_document,
    )
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    missing_key = _post(client, "summarize", document)
    assert missing_key.status_code == 503
    assert "OPENAI_API_KEY" in missing_key.json()["error"]

    monkeypatch.setattr(
        views,
        "summarize_text",
        lambda _text: (_ for _ in ()).throw(AssistantTimeoutError("Timed out safely.")),
    )
    timeout_response = _post(client, "summarize", document)
    assert timeout_response.status_code == 504
    assert timeout_response.json()["error"] == "Timed out safely."


@pytest.mark.django_db
def test_calculator_endpoint_and_request_size_limit(client, user, document):
    client.force_login(user)
    calculation = _post(
        client,
        "calculate",
        document,
        {"expression": "(25 + 5) * 10%"},
    )
    assert calculation.status_code == 200
    assert calculation.json()["data"]["result"] == "3"

    with override_settings(AI_MAX_REQUEST_BYTES=5):
        oversized = _post(client, "calculate", document, {"expression": "1 + 1"})
    assert oversized.status_code == 413


@pytest.mark.django_db
def test_ai_endpoints_require_csrf(client, user, document):
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(user)
    response = _post(csrf_client, "calculate", document, {"expression": "1+1"})
    assert response.status_code == 403


@pytest.mark.django_db
@override_settings(AI_MAX_REQUESTS_PER_MINUTE=1)
def test_per_document_request_limit(client, user, document, monkeypatch):
    from ai_assistant import views

    cache.clear()
    monkeypatch.setattr(views, "summarize_text", lambda _text: "Summary.")
    client.force_login(user)

    assert _post(client, "summarize", document).status_code == 200
    limited = _post(client, "summarize", document)
    assert limited.status_code == 429


@pytest.mark.django_db
def test_document_detail_shows_assistant_and_respects_editing_role(
    client, user, other_user, document, monkeypatch
):
    owner_client = client
    owner_client.force_login(user)
    monkeypatch.setenv("OPENAI_API_KEY", "never-render-this-secret")
    owner_page = owner_client.get(reverse("documents:detail", args=[document.pk]))
    assert owner_page.status_code == 200
    assert b"AI Document Assistant" in owner_page.content
    assert b"ai-improve-form" in owner_page.content
    assert b"ai-assistant.js" in owner_page.content
    assert b"never-render-this-secret" not in owner_page.content

    DocumentShare.objects.create(
        document=document,
        shared_with=other_user,
        permission=DocumentShare.Permission.VIEWER,
    )
    viewer_client = Client()
    viewer_client.force_login(other_user)
    viewer_page = viewer_client.get(reverse("documents:detail", args=[document.pk]))
    assert viewer_page.status_code == 200
    assert b"AI Document Assistant" in viewer_page.content
    assert b"ai-question-form" in viewer_page.content
    assert b"ai-calculation-form" in viewer_page.content
    assert b"ai-improve-form" not in viewer_page.content
    assert b"ai-insert-suggestion" not in viewer_page.content
