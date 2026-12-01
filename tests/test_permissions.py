"""P6a Task 1：權限預期表、後端對照表、user_role_check、五種角色可指派。"""
import json
import re
import subprocess
from pathlib import Path

import psycopg
import pytest
from conftest import TEST_PASSWORD, auth_header
from permission_table import ALL_PERMISSIONS, EXPECTED, ROLES

ROOT = Path(__file__).resolve().parents[1]
ROLES_API = "/api/v1/admin/members/roles"
BAD_ROLE = "「角色」不是系統提供的選項"
LOGIN = "/api/v1/auth/userinfo/login/email"
LOGIN_STATUS = "/api/v1/auth/userinfo/login/status"


def test_expected_table_shape():
    assert len(ALL_PERMISSIONS) == 14
    assert EXPECTED["admin"] == ALL_PERMISSIONS
    assert EXPECTED["User"] == frozenset()
    assert "product:read" not in EXPECTED["marketing"]
    assert {r for r, perms in EXPECTED.items() if "service:reply" in perms} == {"admin", "support"}
    assert list(EXPECTED) == ROLES


def test_backend_permissions_match_expected():
    js = (
        "const p = require('./src/utils/permissions');"
        "console.log('OUT' + JSON.stringify({ roles: p.ROLES, perms: p.PERMISSIONS }))"
    )
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", "backend", "node", "-e", js],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    line = next(l for l in proc.stdout.splitlines() if l.startswith("OUT"))
    out = json.loads(line[3:])
    assert out["roles"] == ROLES
    assert set(out["perms"]) == set(EXPECTED)
    for role, perms in out["perms"].items():
        assert len(perms) == len(set(perms)), role
        assert frozenset(perms) == EXPECTED[role], role


def _insert_user(tx, i: int, role: str):
    tx.execute(
        'INSERT INTO "user" (name, email, role, preference1, preference2, preference3) '
        "VALUES (%s, %s, %s, 1, 2, 3)",
        ("P6a 測試", f"p0-role-{i}@example.com", role),
    )


def test_role_check_rejects_unknown(tx):
    row = tx.execute(
        "SELECT conname FROM pg_constraint WHERE conname = 'user_role_check' AND conrelid = '\"user\"'::regclass"
    ).fetchone()
    assert row == ("user_role_check",)
    _insert_user(tx, 0, "User")
    for bad in ("superuser", "user"):
        with pytest.raises(psycopg.errors.CheckViolation):
            with tx.transaction():  # savepoint：失敗後 tx 仍可繼續用
                tx.execute('UPDATE "user" SET role = %s WHERE email = %s', (bad, "p0-role-0@example.com"))


def test_role_check_accepts_staff_roles(tx):
    for i, role in enumerate(ROLES):
        _insert_user(tx, i, role)
    rows = tx.execute("SELECT role FROM \"user\" WHERE email LIKE 'p0-role-%@example.com'").fetchall()
    assert {r[0] for r in rows} == set(ROLES)
    (definition,) = tx.execute(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conname = 'user_role_check' AND conrelid = '\"user\"'::regclass"
    ).fetchone()
    assert set(re.findall(r"'([^']+)'::", definition)) == set(ROLES), definition


@pytest.mark.parametrize("role", [*ROLES, "user"])
def test_change_role_accepts_each_role(api, db, make_user, role):
    admin = make_user(role="admin")
    # 目標為 User 或 user 時，從 support 起始，才真的驗到寫入與 user -> User 正規化
    target = make_user(role="support" if role in ("User", "user") else "User")
    r = api.patch(ROLES_API, headers=auth_header(admin), json={"user_ids": [target["user_id"]], "role": role})
    assert r.status_code == 200, r.text
    (stored,) = db.execute('SELECT role FROM "user" WHERE user_id = %s', (target["user_id"],)).fetchone()
    assert stored == ("User" if role == "user" else role)


def test_change_role_rejects_unknown_role(api, db, make_user):
    admin = make_user(role="admin")
    target = make_user()
    r = api.patch(ROLES_API, headers=auth_header(admin), json={"user_ids": [target["user_id"]], "role": "superuser"})
    assert r.status_code == 400, r.text
    assert r.json()["message"] == BAD_ROLE
    (stored,) = db.execute('SELECT role FROM "user" WHERE user_id = %s', (target["user_id"],)).fetchone()
    assert stored == "User"


def _assert_role_and_permissions(user_data: dict, role: str):
    assert user_data["role"] == role
    perms = user_data["permissions"]
    assert isinstance(perms, list)
    assert len(perms) == len(set(perms))
    assert set(perms) == EXPECTED[role]


@pytest.mark.parametrize("role", ROLES)
def test_login_email_returns_role_and_permissions(api, make_user, role):
    user = make_user(role=role)
    r = api.post(LOGIN, json={"email": user["email"], "password": TEST_PASSWORD})
    assert r.status_code == 200, r.text
    _assert_role_and_permissions(r.json()["data"]["user"], role)


@pytest.mark.parametrize("role", ROLES)
def test_login_status_returns_role_and_permissions(api, make_user, role):
    user = make_user(role=role)
    r = api.get(LOGIN_STATUS, headers=auth_header(user))
    assert r.status_code == 200, r.text
    _assert_role_and_permissions(r.json()["data"]["user"], role)


def test_login_status_reflects_role_change(api, db, make_user):
    user = make_user(role="User")
    header = auth_header(user)  # token 內仍是 User
    db.execute('UPDATE "user" SET role = %s WHERE user_id = %s', ("support", user["user_id"]))
    r = api.get(LOGIN_STATUS, headers=header)
    assert r.status_code == 200, r.text
    _assert_role_and_permissions(r.json()["data"]["user"], "support")
