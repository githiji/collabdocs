import json

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, JsonResponse
from django.views.decorators.http import require_POST

from documents.permissions import can_edit_document, get_accessible_document

from .services.calculation_service import (
    CalculationError,
    calculate_expression as calculate_arithmetic,
)
from .services.document_service import extract_document_text
from .services.openai_service import (
    AssistantConfigurationError,
    AssistantProviderError,
    AssistantRateLimitError,
    AssistantTimeoutError,
    answer_document_question,
    extract_information as extract_document_information,
    improve_writing as improve_text,
    summarize_document as summarize_text,
)

MAX_QUESTION_CHARS = 1000
MAX_SELECTED_TEXT_CHARS = 5000
MAX_CALCULATION_CHARS = 200


def _error(message: str, status: int) -> JsonResponse:
    return JsonResponse({"ok": False, "error": message}, status=status)


def _limit_exceeded(user_id: int, document_id: int) -> bool:
    limit = settings.AI_MAX_REQUESTS_PER_MINUTE
    if limit <= 0:
        return True
    key = f"ai-assistant:{user_id}:{document_id}"
    if cache.add(key, 1, timeout=60):
        return False
    try:
        return cache.incr(key) > limit
    except ValueError:
        cache.add(key, 1, timeout=60)
        return False


def _required_string(payload: dict, key: str, maximum: int) -> str | None:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    return value if len(value) <= maximum else None


@require_POST
def _assistant_action(request: HttpRequest, document_id: int, action: str) -> JsonResponse:
    if not request.user.is_authenticated:
        return _error("Authentication is required.", 401)
    content_length = request.META.get("CONTENT_LENGTH")
    if content_length and content_length.isdigit():
        if int(content_length) > settings.AI_MAX_REQUEST_BYTES:
            return _error("The request is too large.", 413)
    if len(request.body) > settings.AI_MAX_REQUEST_BYTES:
        return _error("The request is too large.", 413)
    if request.content_type != "application/json":
        return _error("Content-Type must be application/json.", 415)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return _error("Invalid JSON request.", 400)
    if not isinstance(payload, dict):
        return _error("The request must be a JSON object.", 400)

    try:
        document = get_accessible_document(request.user, document_id)
    except PermissionDenied:
        return _error("You do not have permission to access this document.", 403)
    except Http404:
        return _error("Document not found.", 404)

    if action == "improve" and not can_edit_document(request.user, document):
        return _error("Only document Owners and Editors can improve writing.", 403)
    if _limit_exceeded(request.user.pk, document.pk):
        return _error("Assistant usage limit reached. Try again in a minute.", 429)

    try:
        if action == "calculate":
            expression = _required_string(payload, "expression", MAX_CALCULATION_CHARS)
            if expression is None:
                return _error("Enter a valid calculation of at most 200 characters.", 400)
            return JsonResponse(
                {"ok": True, "data": calculate_arithmetic(expression)}
            )

        if action == "improve":
            selected_text = _required_string(payload, "text", MAX_SELECTED_TEXT_CHARS)
            style = payload.get("style", "clarity")
            if selected_text is None:
                return _error("Enter text of at most 5,000 characters to improve.", 400)
            if not isinstance(style, str) or style not in {
                "grammar",
                "clarity",
                "professional",
                "concise",
                "rewrite",
            }:
                return _error("Select a supported writing style.", 400)
            data = {"suggestion": improve_text(selected_text, style)}
            return JsonResponse({"ok": True, "data": data})

        document_text = extract_document_text(document.content)
        if not document_text:
            return _error("This document does not contain text to analyze.", 400)

        if action == "summarize":
            data = {"summary": summarize_text(document_text)}
        elif action == "ask":
            question = _required_string(payload, "question", MAX_QUESTION_CHARS)
            if question is None:
                return _error("Enter a question of at most 1,000 characters.", 400)
            data = {"answer": answer_document_question(document_text, question)}
        elif action == "extract":
            data = {"extraction": extract_document_information(document_text)}
        else:
            return _error("Unsupported assistant operation.", 404)
    except AssistantConfigurationError as exc:
        return _error(str(exc), 503)
    except AssistantTimeoutError as exc:
        return _error(str(exc), 504)
    except AssistantRateLimitError as exc:
        return _error(str(exc), 503)
    except AssistantProviderError as exc:
        return _error(str(exc), 502)
    except CalculationError as exc:
        return _error(str(exc), 400)

    return JsonResponse({"ok": True, "data": data})


@require_POST
def summarize_document(request: HttpRequest, document_id: int) -> JsonResponse:
    return _assistant_action(request, document_id, "summarize")


@require_POST
def ask_document(request: HttpRequest, document_id: int) -> JsonResponse:
    return _assistant_action(request, document_id, "ask")


@require_POST
def improve_writing(request: HttpRequest, document_id: int) -> JsonResponse:
    return _assistant_action(request, document_id, "improve")


@require_POST
def extract_information(request: HttpRequest, document_id: int) -> JsonResponse:
    return _assistant_action(request, document_id, "extract")


@require_POST
def calculate_expression(request: HttpRequest, document_id: int) -> JsonResponse:
    return _assistant_action(request, document_id, "calculate")
