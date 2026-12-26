"""Every route needs credentials unless it is listed here on purpose."""

import re

import pytest

from app.main import app

PUBLIC = {
    ("GET", "/health"),
    ("GET", "/health/ready"),
    ("GET", "/metrics"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/demo"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/mfa/verify-login"),
    ("POST", "/api/v1/widget/sessions"),
    ("POST", "/api/v1/webhooks/razorpay"),
}


def _operations() -> set[tuple[str, str]]:
    schema = app.openapi()
    documented = {
        (method.upper(), path)
        for path, item in schema["paths"].items()
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    }
    # Routes hidden from the schema still have to be protected.
    direct = {
        (method, route.path)
        for route in app.routes
        for method in getattr(route, "methods", None) or ()
        if method not in {"HEAD", "OPTIONS"}
    }
    docs = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}
    return {op for op in documented | direct if op[1] not in docs}


def test_only_listed_routes_answer_without_credentials(client):
    open_routes = set()
    for method, path in sorted(_operations() - PUBLIC):
        url = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000001", path)
        body = {} if method in {"POST", "PUT", "PATCH"} else None
        status = client.request(method, url, json=body).status_code
        if status not in (401, 403):
            open_routes.add((method, path, status))
    assert open_routes == set()


def test_the_public_list_has_no_stale_entries():
    assert PUBLIC - _operations() == set()


@pytest.mark.parametrize("path", ["/api/v1/admin/seed-public"])
def test_removed_routes_stay_removed(client, path):
    assert client.post(path).status_code == 404
