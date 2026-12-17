from django.urls import path

from . import views

app_name = "ai_assistant"

urlpatterns = [
    path(
        "documents/<int:document_id>/summarize/",
        views.summarize_document,
        name="summarize",
    ),
    path(
        "documents/<int:document_id>/ask/",
        views.ask_document,
        name="ask",
    ),
    path(
        "documents/<int:document_id>/improve/",
        views.improve_writing,
        name="improve",
    ),
    path(
        "documents/<int:document_id>/extract/",
        views.extract_information,
        name="extract",
    ),
    path(
        "documents/<int:document_id>/calculate/",
        views.calculate_expression,
        name="calculate",
    ),
]
