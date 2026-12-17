from django.contrib import admin

from .models import Document, DocumentAttachment, DocumentShare


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    """Admin configuration for documents."""

    list_display = ("title", "owner", "created_at", "updated_at")
    list_filter = ("created_at", "updated_at")
    search_fields = ("title", "owner__username")


@admin.register(DocumentAttachment)
class DocumentAttachmentAdmin(admin.ModelAdmin):
    """Admin configuration for document attachments."""

    list_display = ("original_filename", "document", "file_size", "uploaded_by", "uploaded_at")
    list_filter = ("uploaded_at",)
    search_fields = ("original_filename", "document__title", "uploaded_by__username")


@admin.register(DocumentShare)
class DocumentShareAdmin(admin.ModelAdmin):
    """Admin configuration for document shares."""

    list_display = ("document", "shared_with", "permission", "created_at")
    list_filter = ("permission", "created_at")
    search_fields = (
        "document__title",
        "shared_with__username",
        "shared_with__email",
    )
