import csv
import io
import zipfile
from pathlib import Path

from django import forms

from .models import Document, DocumentAttachment

_ALLOWED_OP_KEYS = {"insert", "retain", "delete", "attributes"}

MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024  # 10 MB

ALLOWED_ATTACHMENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}

_HTML_OR_SCRIPT_SIGNATURES = (
    b"<!doctype html",
    b"<html",
    b"<script",
    b"<?php",
)


def validate_quill_delta(value) -> dict:
    """Validate that value conforms to the Quill Delta JSON structure."""
    if not isinstance(value, dict):
        raise forms.ValidationError("Document content must be a JSON object.")

    if not set(value.keys()) <= {"ops"} or "ops" not in value:
        raise forms.ValidationError("Document content must contain an 'ops' list.")

    ops = value["ops"]
    if not isinstance(ops, list):
        raise forms.ValidationError("Document 'ops' must be a list.")

    for op in ops:
        if not isinstance(op, dict):
            raise forms.ValidationError("Each Delta operation must be a JSON object.")
        if not set(op.keys()) <= _ALLOWED_OP_KEYS:
            raise forms.ValidationError("Delta operation contains unsupported keys.")

        has_insert = "insert" in op
        has_retain = "retain" in op
        has_delete = "delete" in op
        if (has_insert + has_retain + has_delete) != 1:
            raise forms.ValidationError(
                "Each Delta operation must define exactly one of insert, retain, or delete."
            )

        if has_insert and not isinstance(op["insert"], (str, dict)):
            raise forms.ValidationError(
                "Delta insert value must be a string or embed object."
            )
        if has_retain and (
            isinstance(op["retain"], bool)
            or not isinstance(op["retain"], int)
            or op["retain"] < 0
        ):
            raise forms.ValidationError(
                "Delta retain value must be a non-negative integer."
            )
        if has_delete and (
            isinstance(op["delete"], bool)
            or not isinstance(op["delete"], int)
            or op["delete"] < 0
        ):
            raise forms.ValidationError(
                "Delta delete value must be a non-negative integer."
            )
        if "attributes" in op and not isinstance(op["attributes"], dict):
            raise forms.ValidationError(
                "Delta operation attributes must be a JSON object."
            )

    return value


class DocumentTitleForm(forms.ModelForm):
    """Shared form for creating and renaming a document by title."""

    class Meta:
        model = Document
        fields = ("title",)
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "placeholder": "Enter document title",
                    "autofocus": True,
                }
            ),
        }

    def clean_title(self) -> str:
        title = self.cleaned_data.get("title", "").strip()
        if not title:
            raise forms.ValidationError("Document title cannot be empty.")
        return title


class DocumentShareForm(forms.Form):
    email = forms.EmailField(label="Registered user's email")
    permission = forms.ChoiceField(
        choices=(
            ("viewer", "Viewer"),
            ("editor", "Editor"),
        ),
        initial="viewer",
    )


class DocumentSharePermissionForm(forms.Form):
    permission = forms.ChoiceField(
        choices=(
            ("viewer", "Viewer"),
            ("editor", "Editor"),
        ),
    )


class DocumentContentForm(forms.ModelForm):
    """Form for validating and updating structured JSON document content."""

    class Meta:
        model = Document
        fields = ("content",)
        widgets = {
            "content": forms.Textarea(
                attrs={
                    "rows": 12,
                    "class": "font-mono text-sm",
                    "placeholder": '{"ops": [{"insert": "Start writing...\\n"}]}',
                }
            ),
        }

    def clean_content(self):
        content = self.cleaned_data.get("content")
        return validate_quill_delta(content)


def sanitize_original_filename(filename: str) -> str:
    """Strip path traversal segments and unsafe control characters from a filename."""
    cleaned = filename.replace("\\", "/").replace("\x00", "")
    base_name = Path(cleaned).name.strip()
    if not base_name or base_name in {".", ".."}:
        return "attachment"
    if len(base_name) <= 255:
        return base_name
    stem = Path(base_name).stem[: 255 - len(Path(base_name).suffix)]
    return f"{stem}{Path(base_name).suffix}"


def _validate_office_zip(uploaded_file, required_prefix: str, label: str) -> None:
    """Verify an Office OpenXML file is a valid ZIP containing expected XML parts."""
    try:
        with zipfile.ZipFile(uploaded_file, "r") as archive:
            names = set(archive.namelist())
    except (zipfile.BadZipFile, OSError) as exc:
        raise forms.ValidationError(
            f"The uploaded file does not appear to be a valid {label} document."
        ) from exc

    if "[Content_Types].xml" not in names or not any(
        name.startswith(required_prefix) for name in names
    ):
        raise forms.ValidationError(
            f"The uploaded file does not appear to be a valid {label} document."
        )


def _validate_text_payload(raw_bytes: bytes, ext: str) -> None:
    """Ensure TXT/CSV payloads are valid UTF-8 text without binary or HTML signatures."""
    if b"\x00" in raw_bytes or raw_bytes.startswith((b"MZ", b"\x7fELF")):
        raise forms.ValidationError("Executable or binary content is not allowed.")

    lower_head = raw_bytes[:4096].lstrip().lower()
    if any(sig in lower_head for sig in _HTML_OR_SCRIPT_SIGNATURES):
        raise forms.ValidationError("HTML or script content is not allowed.")

    try:
        decoded = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise forms.ValidationError(
            "Text and CSV files must be valid UTF-8 encoded text."
        ) from exc

    if ext == ".csv":
        try:
            list(csv.reader(io.StringIO(decoded)))
        except csv.Error as exc:
            raise forms.ValidationError("The uploaded file is not valid CSV.") from exc


def validate_attachment_file(uploaded_file) -> None:
    """Validate attachment extension, file size, and actual file signature/content."""
    if not uploaded_file:
        raise forms.ValidationError("Please choose a file to upload.")

    safe_name = sanitize_original_filename(uploaded_file.name)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_ATTACHMENT_TYPES:
        raise forms.ValidationError(
            "Unsupported file type. Allowed formats: PDF, DOCX, XLSX, CSV, TXT, PNG, JPG/JPEG."
        )

    if uploaded_file.size is None or uploaded_file.size <= 0:
        raise forms.ValidationError("Uploaded file cannot be empty.")

    if uploaded_file.size > MAX_ATTACHMENT_SIZE:
        raise forms.ValidationError("File size exceeds the 10 MB limit.")

    try:
        uploaded_file.seek(0)
        if ext in {".docx", ".xlsx"}:
            prefix = "word/" if ext == ".docx" else "xl/"
            _validate_office_zip(uploaded_file, prefix, ext.lstrip(".").upper())
            return

        if ext in {".txt", ".csv"}:
            _validate_text_payload(uploaded_file.read(), ext)
            return

        header = uploaded_file.read(32)
        if ext == ".pdf" and not header.lstrip().startswith(b"%PDF-"):
            raise forms.ValidationError("The uploaded file is not a valid PDF document.")
        if ext == ".png" and not header.startswith(b"\x89PNG\r\n\x1a\n"):
            raise forms.ValidationError("The uploaded file is not a valid PNG image.")
        if ext in {".jpg", ".jpeg"} and not header.startswith(b"\xff\xd8\xff"):
            raise forms.ValidationError("The uploaded file is not a valid JPEG image.")
    finally:
        uploaded_file.seek(0)


class DocumentAttachmentForm(forms.ModelForm):
    """Form for validating and uploading a document attachment."""

    class Meta:
        model = DocumentAttachment
        fields = ("file",)
        widgets = {
            "file": forms.ClearableFileInput(
                attrs={
                    "accept": ".pdf,.docx,.xlsx,.csv,.txt,.png,.jpg,.jpeg",
                    "class": "block w-full text-sm text-slate-700 file:mr-4 file:py-2 file:px-4 file:rounded-md file:border-0 file:text-sm file:font-medium file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100",
                }
            )
        }

    def clean_file(self):
        uploaded_file = self.cleaned_data.get("file")
        validate_attachment_file(uploaded_file)
        return uploaded_file
