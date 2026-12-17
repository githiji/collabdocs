from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from documents.views import document_list


def home_view(request: HttpRequest) -> HttpResponse:
    """Render the public landing page, or redirect authenticated users to the dashboard."""
    if request.user.is_authenticated:
        return redirect("core:dashboard")
    return render(request, "core/home.html")


@login_required
def dashboard_view(request: HttpRequest) -> HttpResponse:
    """Delegate the authenticated dashboard directly to the document dashboard view."""
    return document_list(request)
