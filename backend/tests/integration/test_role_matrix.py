"""Every role against every protected endpoint.

ROLE_MATRIX lists each protected endpoint and which roles may use it. A second test
walks the real OpenAPI document and FAILS if any secured endpoint is missing from the
matrix, so a new endpoint cannot be added in a later phase without being listed here.
"""

import pytest

API = "/api/v1"
ALL = ("member", "librarian", "admin")
STAFF = ("librarian", "admin")
ADMIN = ("admin",)

# (method, openapi path, allowed roles, url, json body)
ROLE_MATRIX = [
    ("GET", "/auth/me", ALL, "/auth/me", None),
    ("GET", "/users", ADMIN, "/users", None),
    ("GET", "/users/{user_id}", ADMIN, "/users/{other}", None),
    ("PATCH", "/users/{user_id}", ADMIN, "/users/{other}", {"name": "Someone Else"}),
    ("PATCH", "/users/{user_id}/role", ADMIN, "/users/{other}/role", {"role": "member"}),
    ("PATCH", "/users/{user_id}/active", ADMIN, "/users/{other}/active", {"is_active": True}),
    ("GET", "/members", STAFF, "/members?q=ab", None),
    ("GET", "/audit-logs", ADMIN, "/audit-logs", None),
]

PUBLIC = {
    ("GET", "/health"),
    ("POST", "/auth/register"),
    ("POST", "/auth/login"),
}


@pytest.fixture
def people(create_user, headers_for):
    users = {role: create_user(role) for role in ALL}
    users["other"] = create_user("member")  # a target that is nobody's own account
    return users, {role: headers_for(users[role]) for role in ALL}


@pytest.mark.parametrize("role", ["anonymous", *ALL])
@pytest.mark.parametrize(
    ("method", "path", "allowed", "url", "body"),
    ROLE_MATRIX,
    ids=[f"{m} {p}" for m, p, *_ in ROLE_MATRIX],
)
def test_role_against_endpoint(client, people, role, method, path, allowed, url, body):
    users, headers = people
    url = f"{API}{url.format(other=users['other'].id)}"
    response = client.request(method, url, json=body, headers=headers.get(role, {}))
    if role == "anonymous":
        assert response.status_code == 401
    elif role in allowed:
        assert response.status_code not in (401, 403), response.text
    else:
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden"


def test_every_secured_endpoint_is_in_the_matrix(app):
    in_matrix = {(method, path) for method, path, *_ in ROLE_MATRIX}
    missing = []
    for path, operations in app.openapi()["paths"].items():
        short = path.removeprefix(API)
        for method, operation in operations.items():
            key = (method.upper(), short)
            secured = bool(operation.get("security"))
            if secured and key not in in_matrix:
                missing.append(key)
            if not secured and key not in PUBLIC:
                missing.append(("NOT SECURED AND NOT LISTED PUBLIC", *key))
    assert missing == []


def test_public_endpoints_really_are_public(client):
    assert client.get(f"{API}/health").status_code == 200
