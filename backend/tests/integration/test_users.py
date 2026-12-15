import pytest

from app.models.user import User

API = "/api/v1"


def test_admin_lists_users_with_pagination(client, admin, headers_for, create_user):
    for _ in range(4):
        create_user("member")
    response = client.get(f"{API}/users?page=2&page_size=2", headers=headers_for(admin))
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 5 and body["page"] == 2 and body["page_size"] == 2
    assert len(body["items"]) == 2
    assert "password_hash" not in response.text


def test_page_size_above_maximum_is_rejected(client, admin, headers_for):
    response = client.get(f"{API}/users?page_size=101", headers=headers_for(admin))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "page_size_too_large"
    assert client.get(f"{API}/users?page_size=100", headers=headers_for(admin)).status_code == 200


@pytest.mark.parametrize("query", ["page=0", "page_size=0", "page=abc"])
def test_bad_paging_values_are_422(client, admin, headers_for, query):
    assert client.get(f"{API}/users?{query}", headers=headers_for(admin)).status_code == 422


def test_filter_users_by_role_and_text(client, admin, headers_for, create_user):
    create_user("librarian", name="Lata Librarian")
    create_user("member", name="Mohan Member")
    headers = headers_for(admin)
    by_role = client.get(f"{API}/users?role=librarian", headers=headers).json()
    assert [u["name"] for u in by_role["items"]] == ["Lata Librarian"]
    by_text = client.get(f"{API}/users?q=mohan", headers=headers).json()
    assert by_text["total"] == 1


def test_get_user_and_404(client, admin, member, headers_for):
    headers = headers_for(admin)
    assert client.get(f"{API}/users/{member.id}", headers=headers).json()["email"] == member.email
    missing = client.get(f"{API}/users/9999", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "user_not_found"


def test_update_profile_writes_audit_with_before_and_after(
    client, admin, member, headers_for, audit_rows
):
    response = client.patch(
        f"{API}/users/{member.id}",
        json={"name": "Renamed Member"},
        headers=headers_for(admin),
    )
    assert response.status_code == 200 and response.json()["name"] == "Renamed Member"
    [row] = audit_rows("user.updated")
    assert row.actor_id == admin.id and row.entity_id == member.id
    assert row.before["name"] == member.name and row.after["name"] == "Renamed Member"


def test_update_profile_email_conflict_is_409(client, admin, member, librarian, headers_for):
    response = client.patch(
        f"{API}/users/{member.id}", json={"email": librarian.email}, headers=headers_for(admin)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_taken"


def test_update_with_no_fields_is_422(client, admin, member, headers_for):
    response = client.patch(f"{API}/users/{member.id}", json={}, headers=headers_for(admin))
    assert response.status_code == 422


def test_role_change_audit_has_before_and_after(client, admin, member, headers_for, audit_rows):
    response = client.patch(
        f"{API}/users/{member.id}/role", json={"role": "librarian"}, headers=headers_for(admin)
    )
    assert response.status_code == 200 and response.json()["role"] == "librarian"
    [row] = audit_rows("user.role_changed")
    assert row.before["role"] == "member" and row.after["role"] == "librarian"
    assert row.after["token_version"] == row.before["token_version"] + 1


def test_setting_the_same_role_changes_nothing_and_writes_no_audit(
    client, admin, member, headers_for, audit_rows
):
    client.patch(
        f"{API}/users/{member.id}/role", json={"role": "member"}, headers=headers_for(admin)
    )
    assert audit_rows() == []


def test_invalid_role_is_422(client, admin, member, headers_for):
    response = client.patch(
        f"{API}/users/{member.id}/role", json={"role": "superuser"}, headers=headers_for(admin)
    )
    assert response.status_code == 422


def test_admin_cannot_change_own_role_or_disable_self(client, admin, headers_for, db_rows):
    headers = headers_for(admin)
    role = client.patch(f"{API}/users/{admin.id}/role", json={"role": "member"}, headers=headers)
    active = client.patch(
        f"{API}/users/{admin.id}/active", json={"is_active": False}, headers=headers
    )
    assert role.status_code == active.status_code == 409
    assert role.json()["error"]["code"] == "cannot_modify_self"
    [user] = db_rows(User)
    assert user.role == "admin" and user.is_active


def test_disable_and_enable_are_audited(client, admin, member, headers_for, audit_rows):
    headers = headers_for(admin)
    client.patch(f"{API}/users/{member.id}/active", json={"is_active": False}, headers=headers)
    client.patch(f"{API}/users/{member.id}/active", json={"is_active": True}, headers=headers)
    assert len(audit_rows("user.disabled")) == 1
    assert len(audit_rows("user.enabled")) == 1


# ------------------------------------------------- librarian member lookup


def test_librarian_finds_members_and_sees_only_basic_details(
    client, librarian, headers_for, create_user
):
    create_user("member", name="Anita Rao", email="anita.rao@example.com")
    response = client.get(f"{API}/members?q=anita", headers=headers_for(librarian))
    assert response.status_code == 200
    [item] = response.json()["items"]
    assert set(item) == {"id", "name", "email"}
    assert item["email"] == "anita.rao@example.com"


def test_member_lookup_matches_email_too(client, librarian, headers_for, create_user):
    create_user("member", name="Someone", email="unique.handle@example.com")
    body = client.get(f"{API}/members?q=unique.handle", headers=headers_for(librarian)).json()
    assert body["total"] == 1


def test_member_lookup_excludes_staff_and_disabled_accounts(
    client, librarian, headers_for, create_user
):
    create_user("admin", name="Zed Admin")
    create_user("librarian", name="Zed Librarian")
    create_user("member", name="Zed Disabled", is_active=False)
    create_user("member", name="Zed Active")
    body = client.get(f"{API}/members?q=zed", headers=headers_for(librarian)).json()
    assert [m["name"] for m in body["items"]] == ["Zed Active"]


def test_member_lookup_treats_percent_as_a_literal(client, librarian, headers_for, create_user):
    create_user("member", name="Plain Name")
    body = client.get(f"{API}/members?q=%25%25", headers=headers_for(librarian)).json()
    assert body["total"] == 0  # "%%" is not a wildcard that matches everyone


def test_member_lookup_needs_at_least_two_characters(client, librarian, headers_for):
    assert client.get(f"{API}/members?q=a", headers=headers_for(librarian)).status_code == 422
    assert client.get(f"{API}/members", headers=headers_for(librarian)).status_code == 422


def test_admin_can_use_member_lookup_too(client, admin, headers_for):
    assert client.get(f"{API}/members?q=ab", headers=headers_for(admin)).status_code == 200
