import os

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")


def pytest_configure(config):
    from django.conf import settings

    _ = settings.INSTALLED_APPS


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(
        username="ai-owner",
        email="ai-owner@example.com",
        password="strong-password-123",
    )


@pytest.fixture
def other_user(django_user_model):
    return django_user_model.objects.create_user(
        username="ai-recipient",
        email="ai-recipient@example.com",
        password="strong-password-123",
    )


@pytest.fixture
def document(user):
    from documents.models import Document

    return Document.objects.create(
        title="Assistant test document",
        content={"ops": [{"insert": "Project closes on June 2.\n"}]},
        owner=user,
    )
