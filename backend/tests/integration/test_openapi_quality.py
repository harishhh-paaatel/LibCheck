"""Fails if any endpoint is missing documentation. Covers every route, now and in future phases."""

import pytest

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def all_operations(app):
    schema = app.openapi()
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            if method in HTTP_METHODS:
                yield f"{method.upper()} {path}", operation


def test_there_are_endpoints_to_check(app):
    assert list(all_operations(app))


def test_every_route_is_under_api_v1(app):
    for path in app.openapi()["paths"]:
        assert path.startswith("/api/v1/"), path


@pytest.fixture
def operations(app):
    return list(all_operations(app))


def test_every_endpoint_has_summary_and_description(operations):
    for name, op in operations:
        assert op.get("summary", "").strip(), f"{name} has no summary"
        assert op.get("description", "").strip(), f"{name} has no description"


def test_every_endpoint_documents_a_response_model(operations):
    for name, op in operations:
        ok = {c: r for c, r in op["responses"].items() if c.startswith("2")}
        assert ok, f"{name} has no success response"
        for code, response in ok.items():
            if code != "204":
                assert response.get("content", {}).get("application/json", {}).get("schema"), (
                    f"{name} {code} has no response model"
                )


def test_every_endpoint_documents_error_responses(operations):
    for name, op in operations:
        errors = [c for c in op["responses"] if c[0] in "45" and c != "422"]
        assert errors, f"{name} lists no error responses"


def test_422_responses_use_the_standard_error_model(operations):
    for name, op in operations:
        if "422" in op["responses"]:
            schema = op["responses"]["422"]["content"]["application/json"]["schema"]
            assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, name


def test_secured_endpoints_document_401(operations):
    for name, op in operations:
        if op.get("security"):
            assert "401" in op["responses"], f"{name} is secured but does not list 401"


def test_every_endpoint_with_a_body_has_a_request_model(operations):
    for name, op in operations:
        if "requestBody" in op:
            content = op["requestBody"]["content"]
            assert any("schema" in c for c in content.values()), f"{name} has no request model"
