from collections.abc import Mapping

from django.conf import settings


def extract_document_text(content: object, max_chars: int | None = None) -> str:
    """Convert supported Quill text inserts into bounded plain text."""
    limit = max_chars if max_chars is not None else settings.AI_MAX_DOCUMENT_CHARS
    if limit <= 0 or not isinstance(content, Mapping):
        return ""

    operations = content.get("ops")
    if not isinstance(operations, list):
        return ""

    text_parts = []
    for operation in operations:
        if not isinstance(operation, Mapping):
            continue
        inserted = operation.get("insert")
        if isinstance(inserted, str):
            text_parts.append(inserted)

    return "".join(text_parts)[:limit].strip()
