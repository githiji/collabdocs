import json
from pathlib import Path

from django import forms as django_forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .forms import (
    ALLOWED_ATTACHMENT_TYPES,
    DocumentAttachmentForm,
    DocumentContentForm,
    DocumentShareForm,
    DocumentSharePermissionForm,
    DocumentTitleForm,
    sanitize_original_filename,
    validate_quill_delta,
)
from .models import Document, DocumentAttachment, DocumentShare
from .permissions import (
    can_edit_document,
    get_accessible_document,
    get_editable_document,
    get_owned_document,
    get_user_document_role,
    is_document_owner,
)


@login_required
@require_GET
def document_list(request: HttpRequest) -> HttpResponse:
    """Display documents owned by the user and documents shared with them."""
    documents = Document.objects.filter(owner=request.user)
    shared_shares = DocumentShare.objects.filter(
        shared_with=request.user
    ).select_related("document", "document__owner")
    return render(
        request,
        "documents/list.html",
        {
            "documents": documents,
            "shared_shares": shared_shares,
            "create_form": DocumentTitleForm(),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def document_create(request: HttpRequest) -> HttpResponse:
    """Create a new document owned by the authenticated user."""
    form = DocumentTitleForm(request.POST or None)
    if request.method == "POST":
        if form.is_valid():
            document = form.save(commit=False)
            # Always bind ownership on the server from the authenticated session.
            document.owner = request.user
            document.save()
            messages.success(request, f'Created "{document.title}".')
            return redirect("documents:detail", pk=document.pk)
        return render(request, "documents/create.html", {"form": form}, status=400)

    return render(request, "documents/create.html", {"form": form})


def _detail_context(
    document: Document,
    user,
    *,
    content_form=None,
    attachment_form=None,
    share_form=None,
) -> dict:
    """Build shared context for rendering the document detail page."""
    owner = is_document_owner(user, document)
    return {
        "document": document,
        "role": get_user_document_role(user, document),
        "is_owner": owner,
        "can_edit": can_edit_document(user, document),
        "rename_form": DocumentTitleForm(instance=document),
        "content_form": content_form or DocumentContentForm(instance=document),
        "attachment_form": attachment_form or DocumentAttachmentForm(),
        "attachments": document.attachments.all(),
        "shares": document.shares.select_related("shared_with").all() if owner else (),
        "share_form": share_form or DocumentShareForm(),
    }


@login_required
@require_GET
def document_detail(request: HttpRequest, pk: int) -> HttpResponse:
    """Render the document detail for its owner or an active share recipient."""
    document = get_accessible_document(request.user, pk)
    return render(
        request,
        "documents/detail.html",
        _detail_context(document, request.user),
    )


@login_required
@require_http_methods(["GET", "POST"])
def document_rename(request: HttpRequest, pk: int) -> HttpResponse:
    """Rename a document for its owner or an Editor recipient."""
    document = get_editable_document(request.user, pk)
    form = DocumentTitleForm(request.POST or None, instance=document)

    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(request, f'Renamed document to "{document.title}".')
            next_url = request.POST.get("next") or request.GET.get("next")
            if next_url and url_has_allowed_host_and_scheme(
                next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)
            return redirect("documents:detail", pk=document.pk)
        return render(
            request,
            "documents/rename.html",
            {"document": document, "form": form},
            status=400,
        )

    return render(
        request,
        "documents/rename.html",
        {"document": document, "form": form},
    )


@login_required
@require_http_methods(["GET", "POST"])
def document_delete(request: HttpRequest, pk: int) -> HttpResponse:
    """Confirm and delete a document owned by the authenticated user."""
    document = get_owned_document(request.user, pk)
    if request.method == "POST":
        title = document.title
        document.delete()
        messages.success(request, f'Deleted "{title}".')
        return redirect("documents:list")

    return render(request, "documents/confirm_delete.html", {"document": document})


@login_required
@require_POST
def document_update_content(request: HttpRequest, pk: int) -> HttpResponse:
    """Validate and save updated JSON content for an owner or Editor."""
    document = get_editable_document(request.user, pk)

    if request.content_type == "application/json":
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JsonResponse({"error": "Invalid JSON payload."}, status=400)

        # Accept either {"content": <delta>} or a bare Delta object; ignore any extra fields like owner.
        content_data = (
            payload["content"]
            if isinstance(payload, dict) and "content" in payload
            else payload
        )
        try:
            validated_delta = validate_quill_delta(content_data)
        except django_forms.ValidationError as exc:
            return JsonResponse({"error": exc.messages[0]}, status=400)

        document.content = validated_delta
        document.save(update_fields=["content", "updated_at"])
        return JsonResponse(
            {
                "status": "saved",
                "updated_at": document.updated_at.isoformat(),
            }
        )

    form = DocumentContentForm(request.POST, instance=document)
    if form.is_valid():
        form.save()
        messages.success(request, "Document content saved.")
        return redirect("documents:detail", pk=document.pk)

    return render(
        request,
        "documents/detail.html",
        _detail_context(document, request.user, content_form=form),
        status=400,
    )


@login_required
@require_POST
def attachment_upload(request: HttpRequest, pk: int) -> HttpResponse:
    """Validate and store a private attachment for an owner or Editor."""
    document = get_editable_document(request.user, pk)
    form = DocumentAttachmentForm(request.POST, request.FILES)
    if form.is_valid():
        uploaded_file = form.cleaned_data["file"]
        safe_name = sanitize_original_filename(uploaded_file.name)
        DocumentAttachment.objects.create(
            document=document,
            file=uploaded_file,
            original_filename=safe_name,
            file_size=uploaded_file.size,
            uploaded_by=request.user,
        )
        messages.success(request, f'Uploaded "{safe_name}".')
        return redirect("documents:detail", pk=document.pk)

    return render(
        request,
        "documents/detail.html",
        _detail_context(document, request.user, attachment_form=form),
        status=400,
    )


@login_required
@require_GET
def attachment_download(
    request: HttpRequest, pk: int, attachment_id: int
) -> HttpResponse:
    """Serve an attachment download after verifying document access."""
    document = get_accessible_document(request.user, pk)
    attachment = get_object_or_404(
        DocumentAttachment,
        pk=attachment_id,
        document=document,
    )

    if not attachment.file or not attachment.file.storage.exists(attachment.file.name):
        raise Http404("Attachment file not found.")

    safe_name = sanitize_original_filename(attachment.original_filename)
    ext = Path(safe_name).suffix.lower()
    content_type = ALLOWED_ATTACHMENT_TYPES.get(ext, "application/octet-stream")

    try:
        file_handle = attachment.file.open("rb")
    except FileNotFoundError as exc:
        raise Http404("Attachment file not found.") from exc

    response = FileResponse(
        file_handle,
        as_attachment=True,
        filename=safe_name,
        content_type=content_type,
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@require_POST
def attachment_delete(
    request: HttpRequest, pk: int, attachment_id: int
) -> HttpResponse:
    """Delete an attachment for an owner or Editor."""
    document = get_editable_document(request.user, pk)
    attachment = get_object_or_404(
        DocumentAttachment,
        pk=attachment_id,
        document=document,
    )
    safe_name = attachment.original_filename
    attachment.delete()
    messages.success(request, f'Deleted attachment "{safe_name}".')
    return redirect("documents:detail", pk=document.pk)


@login_required
@require_POST
def document_share(request: HttpRequest, pk: int) -> HttpResponse:
    """Share a document with an existing user; only its owner may manage shares."""
    document = get_owned_document(request.user, pk)
    form = DocumentShareForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "documents/detail.html",
            _detail_context(document, request.user, share_form=form),
            status=400,
        )

    recipient = (
        get_user_model()
        .objects.filter(email__iexact=form.cleaned_data["email"])
        .first()
    )
    if recipient is None:
        form.add_error("email", "No registered user has this email address.")
    elif recipient.pk == document.owner_id:
        form.add_error("email", "You cannot share a document with yourself.")
    elif DocumentShare.objects.filter(
        document=document, shared_with=recipient
    ).exists():
        form.add_error("email", "This document is already shared with that user.")

    if form.errors:
        return render(
            request,
            "documents/detail.html",
            _detail_context(document, request.user, share_form=form),
            status=400,
        )

    try:
        with transaction.atomic():
            DocumentShare.objects.create(
                document=document,
                shared_with=recipient,
                permission=form.cleaned_data["permission"],
            )
    except IntegrityError:
        form.add_error("email", "This document is already shared with that user.")
        return render(
            request,
            "documents/detail.html",
            _detail_context(document, request.user, share_form=form),
            status=400,
        )

    messages.success(request, f'Shared "{document.title}" with {recipient.email}.')
    return redirect("documents:detail", pk=document.pk)


@login_required
@require_POST
def document_share_permission(request: HttpRequest, pk: int, share_id: int) -> HttpResponse:
    """Change an existing recipient's role; only the document owner may do so."""
    document = get_owned_document(request.user, pk)
    share = get_object_or_404(DocumentShare, pk=share_id, document=document)
    form = DocumentSharePermissionForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Select a valid Viewer or Editor permission.")
        return redirect("documents:detail", pk=document.pk)
    share.permission = form.cleaned_data["permission"]
    share.save(update_fields=["permission"])
    messages.success(request, f"Updated {share.shared_with.email}'s permission.")
    return redirect("documents:detail", pk=document.pk)


@login_required
@require_POST
def document_share_revoke(request: HttpRequest, pk: int, share_id: int) -> HttpResponse:
    """Revoke a recipient's access; only the document owner may do so."""
    document = get_owned_document(request.user, pk)
    share = get_object_or_404(DocumentShare, pk=share_id, document=document)
    recipient_email = share.shared_with.email
    share.delete()
    messages.success(request, f"Revoked access for {recipient_email}.")
    return redirect("documents:detail", pk=document.pk)
