import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver


def attachment_upload_path(instance: "DocumentAttachment", filename: str) -> str:
    """Generate a safe, non-guessable storage path under document_attachments/."""
    ext = Path(filename).suffix.lower()
    return f"document_attachments/{uuid.uuid4().hex}{ext}"


class Document(models.Model):
    """Represents a user-owned document whose content is stored as structured JSON."""

    title = models.CharField(max_length=255)
    content = models.JSONField(default=dict, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="documents",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        return f"{self.title} ({self.owner})"


class DocumentAttachment(models.Model):
    """Represents a private file attached to a document."""

    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="attachments",
    )
    file = models.FileField(upload_to=attachment_upload_path)
    original_filename = models.CharField(max_length=255)
    file_size = models.PositiveBigIntegerField()
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="uploaded_attachments",
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self) -> str:
        return f"{self.original_filename} ({self.document.title})"


class DocumentShare(models.Model):
    """Grants a registered user Viewer or Editor access to a specific document."""

    class Permission(models.TextChoices):
        VIEWER = "viewer", "Viewer"
        EDITOR = "editor", "Editor"

    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name="shares",
    )
    shared_with = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="shared_documents",
    )
    permission = models.CharField(
        max_length=20,
        choices=Permission.choices,
        default=Permission.VIEWER,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["document", "shared_with"],
                name="unique_document_share",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if (
            self.document_id
            and self.shared_with_id
            and self.document.owner_id == self.shared_with_id
        ):
            raise ValidationError("A document cannot be shared with its owner.")

    def save(self, *args, **kwargs):
        if (
            self.document_id
            and self.shared_with_id
            and self.document.owner_id == self.shared_with_id
        ):
            raise ValidationError("A document cannot be shared with its owner.")
        return super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.document.title} -> {self.shared_with} ({self.get_permission_display()})"


@receiver(post_delete, sender=DocumentAttachment)
def delete_attachment_file(sender, instance: DocumentAttachment, **kwargs) -> None:
    """Remove only the deleted attachment's stored file from media storage."""
    if instance.file and instance.file.name:
        storage = instance.file.storage
        if storage.exists(instance.file.name):
            storage.delete(instance.file.name)
