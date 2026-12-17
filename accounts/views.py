from django.contrib import messages
from django.contrib.auth import login
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from .forms import SignUpForm


def signup_view(request: HttpRequest) -> HttpResponse:
    """Register a new user account and sign them in."""
    if request.user.is_authenticated:
        return redirect("core:dashboard")

    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Account created successfully.")
        return redirect("core:dashboard")

    return render(request, "accounts/signup.html", {"form": form})
