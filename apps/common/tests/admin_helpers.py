"""Helpers of the admin tests: they count the database queries of an admin page."""

from django.db import connection
from django.test.client import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse


def autocomplete_query_count(client: Client, app_label: str, model_name: str, field_name: str) -> int:
    """Count the database queries the admin search hint makes for this field."""
    params = {"app_label": app_label, "model_name": model_name, "field_name": field_name}
    with CaptureQueriesContext(connection) as queries:
        response = client.get(reverse("admin:autocomplete"), params)
    assert response.status_code == 200, response.status_code
    return len(queries)


def changelist_query_count(client: Client, model_label: str) -> int:
    """Count the database queries the admin list page makes; model_label looks like "reviews_review"."""
    with CaptureQueriesContext(connection) as queries:
        response = client.get(reverse(f"admin:{model_label}_changelist"))
    assert response.status_code == 200, response.status_code
    return len(queries)
