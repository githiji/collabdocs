from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from .models import Document, DocumentShare


def is_document_owner(user, document: Document) -> bool:
    """Return True when the authenticated user is the owner of the document."""
    return bool(user and user.is_authenticated and document.owner_id == user.id)


def get_user_document_role(user, document: Document) -> str | None:
    """Return 'owner', 'editor', 'viewer', or None for the given user and document."""
    if not user or not user.is_authenticated:
        return None
    if document.owner_id == user.id:
        return "owner"
    return (
        DocumentShare.objects.filter(document=document, shared_with=user)
        .values_list("permission", flat=True)
        .first()
    )


def can_view_document(user, document: Document) -> bool:
    """Return True if the user owns the document or has an active share."""
    return get_user_document_role(user, document) is not None


def can_edit_document(user, document: Document) -> bool:
    """Return True if the user owns the document or holds Editor permission."""
    return get_user_document_role(user, document) in {
        "owner",
        DocumentShare.Permission.EDITOR,
    }


def get_accessible_document(user, pk: int) -> Document:
    """Fetch a document if the user is its owner or an active share recipient."""
    document = get_object_or_404(Document.objects.select_related("owner"), pk=pk)
    if not can_view_document(user, document):
        raise PermissionDenied("You do not have permission to access this document.")
    return document


def get_editable_document(user, pk: int) -> Document:
    """Fetch a document if the user can edit it (owner or editor)."""
    document = get_accessible_document(user, pk)
    if not can_edit_document(user, document):
        raise PermissionDenied("You do not have permission to edit this document.")
    return document


def get_owned_document(user, pk: int) -> Document:
    """Fetch a document only if the user is its owner."""
    document = get_object_or_404(Document.objects.select_related("owner"), pk=pk)
    if not is_document_owner(user, document):
        raise PermissionDenied("Only the document owner can perform this action.")
    return document
