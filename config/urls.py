"""URL configuration for CollabDocs."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("core.urls")),
    path("accounts/", include("accounts.urls")),
    path("documents/", include("documents.urls")),
    path("ai/", include("ai_assistant.urls")),
]
# Private document attachments are served exclusively via authenticated, ownership-checked views.
