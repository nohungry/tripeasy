"""P6a Task 5：後台會員列表（角色、總數、關鍵字、角色篩選、穩定排序、超出頁數、LIKE 跳脫）。
P6a Task 6：換角色（不能改自己、鎖內確認操作者仍是 admin、鎖模式、user_ids 正規化、併發）。
P6a Task 7：解除優惠券綁定只限未使用、未保留（鎖定該列後再刪）。"""
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import requests

from conftest import API_BASE, _db_params, auth_header, wait_until_blocked_by

MEMBERS = "/api/v1/admin/members"
BAD_ROLE = "「角色」不是系統提供的選項"
ROLES = f"{MEMBERS}/roles"
FORBIDDEN = "您沒有權限進行此操作"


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
    """回歸測試：實作已跳脫反斜線（未跳脫時 \\ 會被 LIKE 當成跳脫字元，實際行為是 200 查無資料，不是 500）；鑑別力由突變 (b) 證明。"""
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


# ---- P6a Task 6：換角色 ----


def _role(db, user):
    return db.execute('SELECT role FROM "user" WHERE user_id = %s', (user["user_id"],)).fetchone()[0]


def _patch_roles(api, operator, targets, role):
    return api.patch(ROLES, headers=auth_header(operator), json={"user_ids": [t["user_id"] for t in targets], "role": role})


def test_change_own_role_is_400(api, db, make_user):
    a = make_user(role="admin")
    b = make_user(role="support")
    r = _patch_roles(api, a, [a, b], "User")
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "不能修改自己的角色"
    assert (_role(db, a), _role(db, b)) == ("admin", "support")


def test_demoted_operator_blocked_inside_lock_is_403(api, db, make_user):
    """B 通過 requirePermission 後、取得鎖之前被降級：鎖內檢查必須擋下（holder 扮演 A 先降級 B）。"""
    a = make_user(role="admin")
    b = make_user(role="admin")
    c = make_user(role="support")
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT user_id FROM \"user\" WHERE role = 'admin' ORDER BY user_id FOR UPDATE")
        future = pool.submit(_patch_roles, api, b, [c], "User")
        wait_until_blocked_by(db, holder.info.backend_pid)
        assert not future.done()
        holder.execute('UPDATE "user" SET role = \'User\' WHERE user_id = %s', (b["user_id"],))
        holder.commit()
        r = future.result(timeout=15)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 403, r.text
    assert r.json()["message"] == FORBIDDEN
    assert (_role(db, a), _role(db, b), _role(db, c)) == ("admin", "User", "support")


def test_demoted_operator_sequential_is_403(api, db, make_user):
    """回歸測試：循序版，requirePermission 每次查 DB 就擋下。"""
    a = make_user(role="admin")
    b = make_user(role="admin")
    c = make_user(role="support")
    assert _patch_roles(api, a, [b], "User").status_code == 200
    r = _patch_roles(api, b, [c], "User")
    assert r.status_code == 403, r.text
    assert _role(db, c) == "support"


def test_mutual_demotion_one_200_one_403(api, db, make_user):
    a = make_user(role="admin")
    b = make_user(role="admin")
    for _ in range(8):
        db.execute('UPDATE "user" SET role = \'admin\' WHERE user_id = ANY(%s::uuid[])', ([a["user_id"], b["user_id"]],))
        barrier = threading.Barrier(2, timeout=10)

        def fire(op, target):
            barrier.wait()
            return requests.patch(
                f"{API_BASE}{ROLES}", headers=auth_header(op),
                json={"user_ids": [target["user_id"]], "role": "User"}, timeout=15,
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(fire, a, b), pool.submit(fire, b, a)]
            codes = [f.result(timeout=30) for f in futures]
        assert sorted(codes) == [200, 403], codes
        assert sorted([_role(db, a), _role(db, b)]) == ["User", "admin"]


def test_batch_with_missing_user_is_404_and_writes_nothing(api, db, make_user):
    """404 在 middleware 前置檢查（存在性）；交易原子性由 changeRoles 的單一 UPDATE 保證。"""
    a = make_user(role="admin")
    b = make_user(role="support")
    r = api.patch(ROLES, headers=auth_header(a), json={"user_ids": [b["user_id"], str(uuid.uuid4())], "role": "User"})
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "使用者不存在"
    assert _role(db, b) == "support"


def test_role_change_takes_effect_immediately(api, db, make_user):
    """回歸測試：降級後同一 token 打後台立刻 403。"""
    a = make_user(role="admin")
    b = make_user(role="admin")
    headers = auth_header(b)
    assert api.get(MEMBERS, headers=headers).status_code == 200
    assert _patch_roles(api, a, [b], "User").status_code == 200
    assert api.get(MEMBERS, headers=headers).status_code == 403


def _wait_done(future, timeout=10.0):
    """有期限地輪詢 future，不用固定秒數；逾時回 False。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if future.done():
            return True
        time.sleep(0.05)
    return False


def test_role_change_does_not_conflict_with_key_share_lock(api, db, make_user):
    """鎖模式：換角色只取 FOR NO KEY UPDATE，不與 FK 檢查的 KEY SHARE（例如綁券 INSERT）互卡。"""
    a = make_user(role="admin")
    d = make_user(role="admin")
    c = make_user(role="support")
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute('SELECT 1 FROM "user" WHERE user_id = %s FOR KEY SHARE', (d["user_id"],))
        future = pool.submit(_patch_roles, api, a, [c], "User")
        finished = _wait_done(future)
        holder.rollback()
        assert finished, "換角色被 KEY SHARE 擋住（鎖太強）"
        assert future.result(timeout=15).status_code == 200
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert _role(db, c) == "User"


def test_target_is_locked_in_same_ordered_pass(api, db, make_user):
    """目標與 admin 列在同一趟依 user_id 遞增順序鎖：請求卡在較大的 admin 列時，較小的目標列已被鎖住。"""
    a = make_user(role="admin")
    # 前提：d（較大 id 的 admin）的實體位置（ctid）在 c（較小 id 的目標）之前。
    # 此時若查詢沒有 ORDER BY user_id，Seq Scan 依 block 由低到高會先掃到 d 而卡住，c 還沒被鎖，測試必紅；
    # 兩個前提（id 大小、ctid 先後）都成立才往下，湊不到就失敗，不默默跳過。
    for _ in range(60):
        d = make_user(role="admin")
        c = make_user(role="support")
        d_first = db.execute(
            'SELECT (SELECT ctid FROM "user" WHERE user_id = %s) < (SELECT ctid FROM "user" WHERE user_id = %s)',
            (d["user_id"], c["user_id"]),
        ).fetchone()[0]
        if d["user_id"] > c["user_id"] and d_first:
            break
    else:
        raise AssertionError("找不到 d.id > c.id 且 d 的 ctid 在 c 之前的組合")
    holder = psycopg.connect(**_db_params())
    probe = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute('SELECT 1 FROM "user" WHERE user_id = %s FOR UPDATE', (d["user_id"],))
        future = pool.submit(_patch_roles, api, a, [c], "User")
        wait_until_blocked_by(db, holder.info.backend_pid)
        try:
            probe.execute('SELECT 1 FROM "user" WHERE user_id = %s FOR NO KEY UPDATE NOWAIT', (c["user_id"],))
            locked = False
        except psycopg.errors.LockNotAvailable:
            locked = True
        probe.rollback()
        holder.rollback()
        r = future.result(timeout=15)
    finally:
        holder.rollback()
        probe.rollback()
        holder.close()
        probe.close()
        pool.shutdown(wait=False)
    assert locked, "目標列沒有和 admin 列在同一趟鎖住"
    assert r.status_code == 200, r.text


def test_uppercase_own_id_is_400_self(api, db, make_user):
    a = make_user(role="admin")
    r = _patch_roles(api, a, [{"user_id": a["user_id"].upper()}], "User")
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "不能修改自己的角色"
    assert _role(db, a) == "admin"


def test_uppercase_other_id_is_changed(api, db, make_user):
    a = make_user(role="admin")
    c = make_user(role="support")
    r = _patch_roles(api, a, [{"user_id": c["user_id"].upper()}], "User")
    assert r.status_code == 200, r.text
    assert _role(db, c) == "User"


def test_own_id_in_braces_or_without_hyphens_is_400(api, db, make_user):
    a = make_user(role="admin")
    for variant in ("{" + a["user_id"] + "}", a["user_id"].replace("-", "")):
        r = _patch_roles(api, a, [{"user_id": variant}], "User")
        assert r.status_code == 400, (variant, r.text)
        assert r.json()["message"] == "「使用者」必須是標準格式的 UUID"
        assert _role(db, a) == "admin"


# ---- P6a Task 7：解除優惠券綁定 ----

NOT_UNUSED = "只能解除未使用的優惠券"


def _unbind(api, operator, member, coupon):
    return api.delete(
        f"{MEMBERS}/{member['user_id']}/coupons/unbind",
        headers=auth_header(operator),
        json={"coupon_id": coupon["coupon_id"]},
    )


def _bound(db, member, coupon):
    return (
        db.execute(
            "SELECT count(*) FROM user_coupon WHERE user_id = %s AND coupon_id = %s",
            (member["user_id"], coupon["coupon_id"]),
        ).fetchone()[0]
        == 1
    )


def _reserve_order(make_tour, make_order, member):
    """建一張待付款訂單，回傳 order_id（給保留中的券綁 order_id 用）。"""
    tour = make_tour()
    return make_order(member, tour["tour_id"], payment_status=-1)["order_id"]


def test_unbind_unused_coupon_ok(api, db, make_user, make_coupon):
    """回歸測試：未使用、未保留的券可解除綁定（一開始就綠）。"""
    admin = make_user(role="admin")
    member = make_user()
    coupon = make_coupon(member)
    r = _unbind(api, admin, member, coupon)
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "解除綁定成功"
    assert not _bound(db, member, coupon)


def test_unbind_reserved_coupon_is_409(api, db, make_user, make_tour, make_order, make_coupon):
    admin = make_user(role="admin")
    member = make_user()
    coupon = make_coupon(member, status=-1)
    order_id = _reserve_order(make_tour, make_order, member)
    db.execute(
        "UPDATE user_coupon SET order_id = %s WHERE user_id = %s AND coupon_id = %s",
        (order_id, member["user_id"], coupon["coupon_id"]),
    )
    r = _unbind(api, admin, member, coupon)
    assert r.status_code == 409, r.text
    assert r.json()["message"] == NOT_UNUSED
    assert _bound(db, member, coupon)


def test_unbind_used_coupon_is_409(api, db, make_user, make_coupon):
    admin = make_user(role="admin")
    member = make_user()
    coupon = make_coupon(member, status=1)
    r = _unbind(api, admin, member, coupon)
    assert r.status_code == 409, r.text
    assert r.json()["message"] == NOT_UNUSED
    assert _bound(db, member, coupon)


def test_unbind_waits_for_reservation_then_409(api, db, make_user, make_tour, make_order, make_coupon):
    """holder 扮演預約方：把券改成保留中但不提交；unbind 必須卡在 FOR UPDATE，放行後看到保留中而回 409。"""
    admin = make_user(role="admin")
    member = make_user()
    coupon = make_coupon(member)
    order_id = _reserve_order(make_tour, make_order, member)
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute(
            "UPDATE user_coupon SET status = -1, order_id = %s WHERE user_id = %s AND coupon_id = %s",
            (order_id, member["user_id"], coupon["coupon_id"]),
        )
        future = pool.submit(_unbind, api, admin, member, coupon)
        wait_until_blocked_by(db, holder.info.backend_pid)
        assert not future.done()
        blocked_sql = _blocked_queries(db, holder.info.backend_pid)
        holder.commit()
        r = future.result(timeout=15)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    # 直接證明卡在新增的 SELECT … FOR UPDATE，而不是後面的 DELETE
    assert blocked_sql and all("FOR UPDATE" in q and not q.lstrip().upper().startswith("DELETE") for q in blocked_sql), blocked_sql
    assert r.status_code == 409, r.text
    assert r.json()["message"] == NOT_UNUSED
    assert _bound(db, member, coupon)


def _blocked_queries(db, holder_pid):
    return [
        row[0]
        for row in db.execute(
            "SELECT query FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))", (holder_pid,)
        ).fetchall()
    ]


def test_unbind_unused_status_with_order_id_is_409(api, db, make_user, make_tour, make_order, make_coupon):
    """防禦性條件：status 仍是 0 但 order_id 非空的列也不可刪（只有 order_id 條件能擋下）。"""
    admin = make_user(role="admin")
    member = make_user()
    coupon = make_coupon(member)
    order_id = _reserve_order(make_tour, make_order, member)
    db.execute(
        "UPDATE user_coupon SET order_id = %s WHERE user_id = %s AND coupon_id = %s",
        (order_id, member["user_id"], coupon["coupon_id"]),
    )
    r = _unbind(api, admin, member, coupon)
    assert r.status_code == 409, r.text
    assert r.json()["message"] == NOT_UNUSED
    assert _bound(db, member, coupon)


def test_unbind_row_deleted_while_waiting_is_404(api, db, make_user, make_coupon):
    """鎖內 404：holder 刪掉該列但不提交，middleware 的不加鎖讀取仍看得到列；請求卡在 FOR UPDATE，放行後回 404 而非 500。"""
    admin = make_user(role="admin")
    member = make_user()
    coupon = make_coupon(member)
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute(
            "DELETE FROM user_coupon WHERE user_id = %s AND coupon_id = %s", (member["user_id"], coupon["coupon_id"])
        )
        future = pool.submit(_unbind, api, admin, member, coupon)
        wait_until_blocked_by(db, holder.info.backend_pid)
        assert not future.done()
        holder.commit()
        r = future.result(timeout=15)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "查無此優惠卷綁定"
    assert not _bound(db, member, coupon)
