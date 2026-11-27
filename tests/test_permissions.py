"""P6a Task 1：權限預期表、後端對照表、user_role_check、五種角色可指派。"""
import json
import subprocess
from pathlib import Path

import psycopg
import pytest
from conftest import auth_header
from permission_table import ALL_PERMISSIONS, EXPECTED, ROLES

ROOT = Path(__file__).resolve().parents[1]
ROLES_API = "/api/v1/admin/members/roles"
BAD_ROLE = "「角色」不是系統提供的選項"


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


def test_role_check_rejects_unknown(tx):
    (name,) = tx.execute("SELECT conname FROM pg_constraint WHERE conname = 'user_role_check'").fetchone() or (None,)
    assert name == "user_role_check"
    for bad in ("superuser", "user"):
        with pytest.raises(psycopg.errors.CheckViolation):
            tx.execute('UPDATE "user" SET role = %s WHERE email = %s', (bad, "alice@example.com"))
        tx.rollback()


def test_role_check_accepts_staff_roles(tx):
    for i, role in enumerate(ROLES):
        tx.execute(
            'INSERT INTO "user" (name, email, role, preference1, preference2, preference3) '
            "VALUES (%s, %s, %s, 1, 2, 3)",
            ("P6a 測試", f"p6a-role-{i}@example.com", role),
        )


@pytest.mark.parametrize("role", [*ROLES, "user"])
def test_change_role_accepts_each_role(api, db, make_user, role):
    admin = make_user(role="admin")
    target = make_user()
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
