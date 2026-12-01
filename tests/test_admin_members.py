"""P6a Task 5：後台會員列表（角色、總數、關鍵字、角色篩選、穩定排序、超出頁數、LIKE 跳脫）。"""
import uuid

from conftest import auth_header

MEMBERS = "/api/v1/admin/members"
BAD_ROLE = "「角色」不是系統提供的選項"


def _members(db, make_user, n, tag, role="User"):
    """建 n 個名字含專屬關鍵字 tag 的會員。"""
    users = [make_user(role=role) for _ in range(n)]
    for i, u in enumerate(users):
        db.execute('UPDATE "user" SET name = %s WHERE user_id = %s', (f"p0-{tag}-{i}", u["user_id"]))
    return users


def _data(r):
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_members_list_has_role_and_total(api, db, make_user):
    admin = make_user(role="admin")
    tag = uuid.uuid4().hex[:8]
    _members(db, make_user, 3, tag)
    d = _data(api.get(MEMBERS, params={"keyword": tag}, headers=auth_header(admin)))
    assert d["total"] == 3
    assert len(d["data"]) == 3
    assert all(row["role"] == "User" for row in d["data"])


def test_members_list_params_optional(api, make_user):
    admin = make_user(role="admin")
    d = _data(api.get(MEMBERS, headers=auth_header(admin)))
    assert isinstance(d["total"], int)
    assert isinstance(d["data"], list)
    assert len(d["data"]) <= 4  # 預設 limit


def test_members_keyword_matches_name_or_email(api, db, make_user):
    admin = make_user(role="admin")
    tag = uuid.uuid4().hex[:8]
    by_name = make_user()
    db.execute('UPDATE "user" SET name = %s WHERE user_id = %s', (f"p0-{tag}-name", by_name["user_id"]))
    by_email = make_user(email=f"p0-{tag}-mail@example.com")
    other = make_user()
    d = _data(api.get(MEMBERS, params={"keyword": tag.upper()}, headers=auth_header(admin)))
    ids = {row["user_id"] for row in d["data"]}
    assert d["total"] == 2
    assert ids == {by_name["user_id"], by_email["user_id"]}
    assert other["user_id"] not in ids


def test_members_role_filter(api, db, make_user):
    admin = make_user(role="admin")
    tag = uuid.uuid4().hex[:8]
    sup = _members(db, make_user, 1, tag, role="support")
    _members(db, make_user, 1, tag, role="User")
    d = _data(api.get(MEMBERS, params={"keyword": tag, "role": "support"}, headers=auth_header(admin)))
    assert d["total"] == 1
    assert [row["user_id"] for row in d["data"]] == [sup[0]["user_id"]]
    d = _data(api.get(MEMBERS, params={"role": "support", "limit": 50}, headers=auth_header(admin)))
    assert d["data"] and all(row["role"] == "support" for row in d["data"])


def test_members_sort_tie_break(api, db, make_user):
    admin = make_user(role="admin")
    tag = uuid.uuid4().hex[:8]
    users = _members(db, make_user, 7, tag)
    db.execute(
        'UPDATE "user" SET created_at = %s WHERE user_id = ANY(%s::uuid[])',
        ("2030-01-01T00:00:00Z", [u["user_id"] for u in users]),
    )
    expected = sorted(u["user_id"] for u in users)
    got = []
    for page in range(1, 5):  # 7 筆、limit=2 → 4 頁
        d = _data(api.get(MEMBERS, params={"keyword": tag, "limit": 2, "page": page}, headers=auth_header(admin)))
        assert d["total"] == 7
        assert len(d["data"]) == (2 if page < 4 else 1)
        got += [row["user_id"] for row in d["data"]]
    assert got == expected  # 遞增、不重複、不遺漏


def test_members_page_past_end_keeps_total(api, db, make_user):
    admin = make_user(role="admin")
    tag = uuid.uuid4().hex[:8]
    _members(db, make_user, 3, tag)
    d = _data(api.get(MEMBERS, params={"keyword": tag, "limit": 2, "page": 99}, headers=auth_header(admin)))
    assert d["data"] == []
    assert d["total"] == 3


def test_members_keyword_percent_is_literal(api, db, make_user):
    admin = make_user(role="admin")
    tag = uuid.uuid4().hex[:8]
    a, b = make_user(), make_user()
    db.execute('UPDATE "user" SET name = %s WHERE user_id = %s', (f"p0-{tag}-100%off", a["user_id"]))
    db.execute('UPDATE "user" SET name = %s WHERE user_id = %s', (f"p0-{tag}-plain", b["user_id"]))
    d = _data(api.get(MEMBERS, params={"keyword": f"{tag}-100%"}, headers=auth_header(admin)))
    assert [row["user_id"] for row in d["data"]] == [a["user_id"]]
    d = _data(api.get(MEMBERS, params={"keyword": "%", "limit": 50}, headers=auth_header(admin)))
    assert a["user_id"] in {row["user_id"] for row in d["data"]}
    assert b["user_id"] not in {row["user_id"] for row in d["data"]}


def test_members_keyword_underscore_is_literal(api, db, make_user):
    """回歸測試：實作已跳脫 _；鑑別力由突變 (b) 證明。"""
    admin = make_user(role="admin")
    tag = uuid.uuid4().hex[:8]
    a, b = make_user(), make_user()
    db.execute('UPDATE "user" SET name = %s WHERE user_id = %s', (f"p0-{tag}_x", a["user_id"]))
    db.execute('UPDATE "user" SET name = %s WHERE user_id = %s', (f"p0-{tag}-x", b["user_id"]))
    d = _data(api.get(MEMBERS, params={"keyword": f"{tag}_x"}, headers=auth_header(admin)))
    assert [row["user_id"] for row in d["data"]] == [a["user_id"]]
    assert d["total"] == 1


def test_members_keyword_backslash_is_literal(api, db, make_user):
    """回歸測試：實作已跳脫反斜線（未跳脫時結尾的 \\ 會讓 LIKE 報錯成 500）；鑑別力由突變 (b) 證明。"""
    admin = make_user(role="admin")
    tag = uuid.uuid4().hex[:8]
    a, b = make_user(), make_user()
    db.execute('UPDATE "user" SET name = %s WHERE user_id = %s', (f"p0-{tag}-a\\b", a["user_id"]))
    db.execute('UPDATE "user" SET name = %s WHERE user_id = %s', (f"p0-{tag}-ab", b["user_id"]))
    d = _data(api.get(MEMBERS, params={"keyword": f"{tag}-a\\"}, headers=auth_header(admin)))
    assert [row["user_id"] for row in d["data"]] == [a["user_id"]]


def test_members_bad_role_is_400(api, make_user):
    admin = make_user(role="admin")
    r = api.get(MEMBERS, params={"role": "boss"}, headers=auth_header(admin))
    assert r.status_code == 400
    assert r.json()["message"] == BAD_ROLE
