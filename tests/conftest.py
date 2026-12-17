import os
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")


def pytest_configure(config):
    """Ensure Django settings module is configured when running pytest directly."""
    import django.conf

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    _ = django.conf.settings.INSTALLED_APPS


@pytest.fixture
def user(django_user_model):
    """Create a primary test user."""
    return django_user_model.objects.create_user(
        username="alice",
        email="alice@example.com",
        password="strong-password-123",
    )


@pytest.fixture
def other_user(django_user_model):
    """Create a secondary test user."""
    return django_user_model.objects.create_user(
        username="bob",
        email="bob@example.com",
        password="strong-password-123",
    )


@pytest.fixture
def document(user):
    """Create a sample document owned by the primary test user."""
    from documents.models import Document

    return Document.objects.create(
        title="Initial Spec",
        content={"ops": [{"insert": "Hello CollabDocs\n"}]},
        owner=user,
    )
