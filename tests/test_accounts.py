import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse

User = get_user_model()


def test_custom_user_model_configured():
    assert settings.AUTH_USER_MODEL == "accounts.User"


@pytest.mark.django_db
def test_home_and_dashboard_access(client, user):
    home_resp = client.get(reverse("core:home"))
    assert home_resp.status_code == 200

    anon_dash = client.get(reverse("core:dashboard"))
    assert anon_dash.status_code == 302

    client.force_login(user)
    auth_dash = client.get(reverse("core:dashboard"))
    assert auth_dash.status_code == 200


@pytest.mark.django_db
def test_signup_login_and_logout(client):
    signup_resp = client.post(
        reverse("accounts:signup"),
        {
            "username": "charlie",
            "email": "charlie@example.com",
            "password1": "ComplexPass123!",
            "password2": "ComplexPass123!",
        },
    )
    assert signup_resp.status_code == 302
    assert signup_resp.url == reverse("core:dashboard")
    assert User.objects.filter(username="charlie").exists()

    logout_resp = client.post(reverse("accounts:logout"))
    assert logout_resp.status_code == 302
    assert logout_resp.url == reverse("core:home")

    login_resp = client.post(
        reverse("accounts:login"),
        {"username": "charlie", "password": "ComplexPass123!"},
    )
    assert login_resp.status_code == 302
    assert login_resp.url == reverse("core:dashboard")
