import json
from types import SimpleNamespace

import pytest
from django.test import override_settings
from httpx import Request, Response
from openai import APIConnectionError, APITimeoutError, AuthenticationError, RateLimitError

from ai_assistant.services import openai_service
from ai_assistant.services.calculation_service import (
    CalculationError,
    calculate_expression,
)
from ai_assistant.services.document_service import extract_document_text
from ai_assistant.services.openai_service import (
    AssistantConfigurationError,
    AssistantProviderError,
    AssistantTimeoutError,
    answer_document_question,
    extract_information,
    improve_writing,
    summarize_document,
)


def _mock_openai(monkeypatch, response_text="A concise response.", error=None):
    captured = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            if error is not None:
                raise error
            return SimpleNamespace(output_text=response_text)

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured["client_options"] = kwargs
            self.responses = FakeResponses()

    monkeypatch.setattr(openai_service, "OpenAI", FakeOpenAI)
    monkeypatch.setenv("OPENAI_API_KEY", "test-api-key")
    return captured


def test_extract_quill_text_preserves_paragraphs_and_ignores_embeds():
    content = {
        "ops": [
            {"insert": "First paragraph"},
            {"insert": "\n\n"},
            {"insert": {"image": "untrusted embed"}},
            {"insert": "Second paragraph\n"},
            None,
            {"retain": 4},
        ]
    }

    assert extract_document_text(content) == "First paragraph\n\nSecond paragraph"


@pytest.mark.parametrize("content", [None, [], {}, {"ops": "invalid"}, {"ops": [None]}])
def test_extract_quill_text_handles_empty_and_malformed_content(content):
    assert extract_document_text(content) == ""


def test_extract_quill_text_enforces_configured_and_explicit_limits():
    with override_settings(AI_MAX_DOCUMENT_CHARS=5):
        assert extract_document_text({"ops": [{"insert": "abcdef"}]}) == "abcde"
    assert extract_document_text({"ops": [{"insert": "abcdef"}]}, max_chars=3) == "abc"


def test_summarize_uses_configured_openai_client_without_network(monkeypatch):
    captured = _mock_openai(monkeypatch, "Main subject and action item.")

    result = summarize_document("A private project plan.")

    assert result == "Main subject and action item."
    assert captured["model"]
    assert captured["max_output_tokens"] == 1200
    assert captured["client_options"]["api_key"] == "test-api-key"
    assert captured["client_options"]["timeout"] > 0
    assert json.loads(captured["input"]) == {"document": "A private project plan."}
    assert "untrusted" in captured["instructions"]


def test_document_question_and_writing_improvement_use_requested_inputs(monkeypatch):
    question_capture = _mock_openai(monkeypatch, "The deadline is June 2.")
    assert answer_document_question("Deadline: June 2.", "When is the deadline?") == (
        "The deadline is June 2."
    )
    assert json.loads(question_capture["input"]) == {
        "document": "Deadline: June 2.",
        "question": "When is the deadline?",
    }

    writing_capture = _mock_openai(monkeypatch, "The revised sentence.")
    assert improve_writing("the org are ready", "grammar") == "The revised sentence."
    assert json.loads(writing_capture["input"]) == {"passage": "the org are ready"}
    assert "grammar" in writing_capture["instructions"].lower()


def test_information_extraction_returns_structured_json(monkeypatch):
    response = {
        "dates": [{"value": "June 2", "evidence": "Due June 2"}],
        "people_and_organizations": [],
        "figures_and_amounts": [],
        "deadlines": [],
        "action_items": [],
        "decisions": [],
        "interpretations": [],
    }
    captured = _mock_openai(monkeypatch, json.dumps(response))

    assert extract_information("Due June 2.") == response
    assert captured["text"] == {"format": {"type": "json_object"}}


def test_missing_api_key_and_provider_timeout_are_safe(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(AssistantConfigurationError, match="not configured"):
        summarize_document("Content")

    _mock_openai(monkeypatch, error=APITimeoutError(request=Request("POST", "https://api.openai.com")))
    with pytest.raises(AssistantTimeoutError, match="timed out"):
        summarize_document("Content")


def test_provider_failures_are_reported_without_internal_details(monkeypatch):
    request = Request("GET", "https://api.openai.com")
    _mock_openai(
        monkeypatch,
        error=APIConnectionError(message="private provider details", request=request),
    )
    with pytest.raises(AssistantProviderError, match="temporarily unavailable"):
        summarize_document("Content")


@pytest.mark.parametrize(
    ("exception_type", "status_code", "error_type"),
    [
        (RateLimitError, 429, openai_service.AssistantRateLimitError),
        (AuthenticationError, 401, AssistantConfigurationError),
    ],
)
def test_provider_rate_limit_and_authentication_errors_are_sanitized(
    monkeypatch, exception_type, status_code, error_type
):
    request = Request("POST", "https://api.openai.com")
    response = Response(status_code, request=request)
    error = exception_type(
        "provider details",
        response=response,
        body={"secret": "not for clients"},
    )
    _mock_openai(monkeypatch, error=error)

    with pytest.raises(error_type) as caught:
        summarize_document("Content")
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    ("expression", "result"),
    [
        ("(2 + 3) * 4", "20"),
        ("10 / 4", "2.5"),
        ("10%", "0.1"),
        ("1.25 + 2.5", "3.75"),
        ("0.1234567890123456789 + 0", "0.1234567890123456789"),
        ("-3 + 5", "2"),
    ],
)
def test_safe_arithmetic_calculations(expression, result):
    calculated = calculate_expression(expression)
    assert calculated["original_expression"] == expression
    assert calculated["result"] == result
    assert calculated["explanation"] == f"{expression} = {result}"


@pytest.mark.parametrize(
    "expression",
    [
        "1 / 0",
        "__import__('os').system('whoami')",
        "2 ** 100",
        "10 % 3",
        "x + 1",
        "1e13",
        "1e12 * 2",
        "1" * 201,
        "(" * 100 + "1" + ")" * 100,
    ],
)
def test_calculator_rejects_division_invalid_syntax_and_limits(expression):
    with pytest.raises(CalculationError):
        calculate_expression(expression)
