"""P6a Task 12：手動取消待付款訂單（會員 POST /user/orders/:id/cancel、後台 POST /admin/orders/:id/cancel）。"""
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
import requests

from conftest import (
    API_BASE,
    SUMMARY_API,
    _db_params,
    auth_header,
    checkout,
    notify,
    order_status,
    ready_order,
    start_payment,
    success_notify,
    travel_point,
    wait_until_blocked_by,
)

MEMBER = "/api/v1/user/orders"
ADMIN = "/api/v1/admin/orders"
NOT_PENDING = "只有待付款的訂單可以取消"
NOT_FOUND = "查無此訂單項目"
EXPIRED = "訂單已逾時"
IN_PROGRESS = "付款處理中，請稍後再試"
DENIED = "您沒有權限進行此操作"
STAFF_ROLES = ["admin", "product_manager", "marketing", "support"]


def _trade_limit_seconds():
    """比照 backend utils/trade.js:7-10、:138-140：值不合法、為 0 或負數退回 600，其餘夾在 60–900。"""
    try:
        value = float(os.environ.get("NEWEBPAY_TRADE_LIMIT_SECONDS", ""))
    except ValueError:
        value = 0.0
    if not (value > 0 and value != float("inf")):
        value = 600.0
    return int(min(max(value, 60), 900))


def member_cancel(api, user, order_id):
    return api.post(f"{MEMBER}/{order_id}/cancel", headers=auth_header(user), timeout=10)


def admin_cancel(api, staff, order_id):
    return api.post(f"{ADMIN}/{order_id}/cancel", headers=auth_header(staff), timeout=10)


def age(db, order_id, minutes):
    db.execute("UPDATE orders SET created_at = now() - make_interval(mins => %s) WHERE order_id = %s", (minutes, order_id))


def pending_order(api, db, make_user, make_tour, status, **kw):
    """建出 -1（只 checkout）或 0（preview 後）的訂單；回傳 (user, order_id)。"""
    if status == 0:
        return ready_order(api, db, make_user, make_tour, **kw)
    user = kw.pop("user", None) or make_user()
    return user, checkout(api, user, [make_tour(price=1000)])


# ---- 狀態

@pytest.mark.parametrize("status", [-1, 0])
def test_member_cancel_status_minus1_and_0(api, db, make_user, make_tour, status):
    user, order_id = pending_order(api, db, make_user, make_tour, status)
    assert order_status(db, order_id) == (status, {status})
    r = member_cancel(api, user, order_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["message"] == "訂單已取消"
    assert body["data"] == {"order_id": order_id, "payment_status": 2}, body
    assert order_status(db, order_id) == (2, {2})


@pytest.mark.parametrize("status", [1, 2, 3, 4])
def test_cancel_non_pending_is_409(api, db, make_user, make_tour, make_order, status):
    user = make_user()
    order = make_order(user, make_tour()["tour_id"], payment_status=status)
    r = member_cancel(api, user, order["order_id"])
    assert (r.status_code, r.json()["message"]) == (409, NOT_PENDING), r.text
    assert order_status(db, order["order_id"]) == (status, {status})


@pytest.mark.parametrize("status", [1, 2, 3, 4])
def test_admin_cancel_non_pending_is_409(api, db, make_user, make_tour, make_order, status):
    staff = make_user(role="support")
    order = make_order(make_user(), make_tour()["tour_id"], payment_status=status)
    r = admin_cancel(api, staff, order["order_id"])
    assert (r.status_code, r.json()["message"]) == (409, NOT_PENDING), r.text
    assert order_status(db, order["order_id"]) == (status, {status})


def test_member_cancel_others_order_is_404(api, db, make_user, make_tour):
    owner, order_id = ready_order(api, db, make_user, make_tour)
    r = member_cancel(api, make_user(), order_id)
    assert (r.status_code, r.json()["message"]) == (404, NOT_FOUND), r.text
    assert order_status(db, order_id) == (0, {0})


def test_cancel_unknown_order_is_404(api, make_user):
    r = member_cancel(api, make_user(), str(uuid.uuid4()))
    assert (r.status_code, r.json()["message"]) == (404, NOT_FOUND), r.text
    r = admin_cancel(api, make_user(role="support"), str(uuid.uuid4()))
    assert (r.status_code, r.json()["message"]) == (404, NOT_FOUND), r.text


@pytest.mark.parametrize("path", [MEMBER, ADMIN])
def test_cancel_malformed_order_id_is_400(api, make_user, path):
    user = make_user(role="support" if path == ADMIN else "User")
    r = api.post(f"{path}/not-a-uuid/cancel", headers=auth_header(user), timeout=10)
    assert r.status_code == 400, r.text


@pytest.mark.parametrize("status", [-1, 0])
def test_support_cancels_any_users_order(api, db, make_user, make_tour, status):
    support = make_user(role="support")
    owner, order_id = pending_order(api, db, make_user, make_tour, status)
    r = admin_cancel(api, support, order_id)
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "訂單已取消"
    assert r.json()["data"] == {"order_id": order_id, "payment_status": 2}, r.text
    assert order_status(db, order_id) == (2, {2})


@pytest.mark.parametrize("who", ["member", "admin"])
def test_cancel_overdue_turns_expired(api, db, make_user, make_tour, who):
    user, order_id = ready_order(api, db, make_user, make_tour)
    age(db, order_id, 61)
    if who == "member":
        r = member_cancel(api, user, order_id)
    else:
        r = admin_cancel(api, make_user(role="support"), order_id)
    assert (r.status_code, r.json()["message"]) == (409, EXPIRED), r.text
    # 必須已持久化（COMMIT），不是只回 409
    assert order_status(db, order_id) == (4, {4})


@pytest.mark.parametrize("who", ["member", "admin"])
def test_cancel_in_progress_is_409(api, db, make_user, make_tour, who):
    user, order_id = ready_order(api, db, make_user, make_tour)
    start_payment(api, user, order_id)
    if who == "member":
        r = member_cancel(api, user, order_id)
    else:
        r = admin_cancel(api, make_user(role="support"), order_id)
    assert (r.status_code, r.json()["message"]) == (409, IN_PROGRESS), r.text
    assert order_status(db, order_id) == (0, {0})


@pytest.mark.parametrize("who", ["member", "admin"])
def test_cancel_after_attempt_deadline_then_notify_does_not_revive(api, db, make_user, make_tour, who):
    """付款嘗試已超過交易時限（NEWEBPAY_TRADE_LIMIT_SECONDS，預設 600 秒）就不算付款處理中：取消成功；之後的付款成功通知只記錄、不復活訂單。"""
    user = make_user()
    db.execute("UPDATE user_level SET travel_point = 100 WHERE user_id = %s", (user["user_id"],))
    _, order_id = ready_order(api, db, make_user, make_tour, {"type": "point", "used_point": 50}, user=user)
    mon, amt, _ = start_payment(api, user, order_id)
    past_deadline = _trade_limit_seconds() + 100
    db.execute(
        "UPDATE payment SET created_at = now() - make_interval(secs => %s) WHERE order_id = %s",
        (past_deadline, order_id),
    )
    if who == "member":
        r = member_cancel(api, user, order_id)
    else:
        r = admin_cancel(api, make_user(role="support"), order_id)
    assert r.status_code == 200, r.text
    assert order_status(db, order_id) == (2, {2})
    assert db.execute(
        "SELECT count(*) FROM point_record WHERE order_id = %s AND type = '減少_確認中'", (order_id,)
    ).fetchone()[0] == 0

    assert notify(api, success_notify(mon, amt)).status_code == 200
    assert order_status(db, order_id) == (2, {2})
    assert db.execute(
        "SELECT count(*) FROM point_record WHERE order_id = %s AND type = '減少_確認中'", (order_id,)
    ).fetchone()[0] == 0
    assert travel_point(db, user) == 100
    # 通知確實走到「訂單非 0」分支並寫入記錄（payment 列在 start_payment 時就存在，筆數沒有鑑別力）
    status, result_time_set, info = db.execute(
        "SELECT payment_status, result_time IS NOT NULL, result_info FROM payment WHERE merchant_order_no = %s",
        (mon,),
    ).fetchone()
    assert (status, result_time_set) == (0, True)
    assert info == f"訂單狀態 2 收到成功通知：notify={amt}", info


# ---- 取消後釋放保留（spec §8 第 5 點）

def test_cancel_releases_reserved_points(api, db, make_user, make_tour):
    user = make_user()
    db.execute("UPDATE user_level SET travel_point = 100 WHERE user_id = %s", (user["user_id"],))
    _, order_id = ready_order(api, db, make_user, make_tour, {"type": "point", "used_point": 50}, user=user)
    held = db.execute(
        "SELECT count(*) FROM point_record WHERE order_id = %s AND type = '減少_確認中'", (order_id,)
    ).fetchone()[0]
    assert held == 1
    assert db.execute("SELECT discount_type, discount_price FROM orders WHERE order_id = %s", (order_id,)).fetchone()[0] is not None

    assert member_cancel(api, user, order_id).status_code == 200
    assert db.execute(
        "SELECT count(*) FROM point_record WHERE order_id = %s AND type = '減少_確認中'", (order_id,)
    ).fetchone()[0] == 0
    assert travel_point(db, user) == 100
    assert db.execute(
        "SELECT discount_type IS NULL, discount_price IS NULL FROM orders WHERE order_id = %s", (order_id,)
    ).fetchone() == (True, True)


def test_cancel_releases_reserved_coupon(api, db, make_user, make_tour, make_coupon):
    user = make_user()
    coupon = make_coupon(user)
    _, order_id = ready_order(
        api, db, make_user, make_tour, {"type": "coupon", "coupon_id": coupon["coupon_id"]}, user=user
    )
    row = db.execute(
        "SELECT status, order_id::text FROM user_coupon WHERE user_id = %s AND coupon_id = %s",
        (user["user_id"], coupon["coupon_id"]),
    ).fetchone()
    assert row == (-1, order_id)
    assert db.execute("SELECT discount_type FROM orders WHERE order_id = %s", (order_id,)).fetchone()[0] is not None

    assert admin_cancel(api, make_user(role="support"), order_id).status_code == 200
    assert db.execute(
        "SELECT status, order_id FROM user_coupon WHERE user_id = %s AND coupon_id = %s",
        (user["user_id"], coupon["coupon_id"]),
    ).fetchone() == (0, None)
    assert db.execute(
        "SELECT discount_type IS NULL, discount_price IS NULL FROM orders WHERE order_id = %s", (order_id,)
    ).fetchone() == (True, True)


# ---- 併發

def test_cancel_waits_for_other_cancel_then_409(api, db, make_user, make_tour):
    """holder 扮演先到的取消：持有 orders 列鎖並把狀態改成 2 不提交；請求必須卡在 lockOrder 的 FOR UPDATE。"""
    user, order_id = ready_order(api, db, make_user, make_tour)
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM orders WHERE order_id = %s FOR UPDATE", (order_id,))
        holder.execute("UPDATE orders SET payment_status = 2 WHERE order_id = %s", (order_id,))
        holder.execute("UPDATE order_item SET payment_status = 2 WHERE order_id = %s", (order_id,))
        future = pool.submit(
            lambda: requests.post(
                f"{API_BASE}{MEMBER}/{order_id}/cancel", headers=auth_header(user), timeout=20
            )
        )
        wait_until_blocked_by(db, holder.info.backend_pid)
        assert not future.done()
        blocked = [
            q for (q,) in db.execute(
                "SELECT query FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))", (holder.info.backend_pid,)
            )
        ]
        assert any('FROM public."orders"' in q and "FOR UPDATE" in q for q in blocked), blocked
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert (r.status_code, r.json()["message"]) == (409, NOT_PENDING), r.text
    assert order_status(db, order_id) == (2, {2})


def test_concurrent_cancel_once(api, db, make_user, make_tour):
    user, order_id = ready_order(api, db, make_user, make_tour)
    barrier = threading.Barrier(2, timeout=10)

    def do_cancel():
        barrier.wait()
        return requests.post(f"{API_BASE}{MEMBER}/{order_id}/cancel", headers=auth_header(user), timeout=15).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(do_cancel) for _ in range(2)]
        codes = [f.result(timeout=30) for f in futures]
    assert sorted(codes) == [200, 409], codes
    assert order_status(db, order_id) == (2, {2})


def test_cancel_and_summary_no_deadlock(api, db, make_user, make_tour):
    user = make_user()
    tour = make_tour(price=1000)
    db.execute("UPDATE user_level SET travel_point = 1000 WHERE user_id = %s", (user["user_id"],))
    for round_no in range(8):
        _, order_id = ready_order(
            api, db, make_user, make_tour, {"type": "point", "used_point": 50}, user=user, tour=tour
        )
        assert db.execute(
            "SELECT count(*) FROM point_record WHERE order_id = %s AND type = '減少_確認中'", (order_id,)
        ).fetchone()[0] == 1
        barrier = threading.Barrier(2, timeout=10)

        def do_cancel():
            barrier.wait()
            return requests.post(
                f"{API_BASE}{MEMBER}/{order_id}/cancel", headers=auth_header(user), timeout=20
            ).status_code

        def do_summary():
            barrier.wait()
            return requests.get(
                f"{API_BASE}{SUMMARY_API}/{order_id}", headers=auth_header(user), timeout=20
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_cancel = pool.submit(do_cancel)
            f_summary = pool.submit(do_summary)
            cancel_code = f_cancel.result(timeout=30)
            summary_code = f_summary.result(timeout=30)
        assert cancel_code == 200, (round_no, cancel_code)
        assert summary_code == 200, (round_no, summary_code)
        assert order_status(db, order_id) == (2, {2}), round_no
        assert db.execute(
            "SELECT count(*) FROM point_record WHERE order_id = %s AND type = '減少_確認中'", (order_id,)
        ).fetchone()[0] == 0, round_no


# ---- 權限

def test_member_cancel_without_token_is_401(api, db, make_user, make_tour):
    _, order_id = ready_order(api, db, make_user, make_tour)
    r = api.post(f"{MEMBER}/{order_id}/cancel", timeout=10)
    assert r.status_code == 401, r.text
    assert order_status(db, order_id) == (0, {0})


@pytest.mark.parametrize("role", STAFF_ROLES)
def test_staff_member_cancel_is_403(api, db, make_user, make_tour, role):
    _, order_id = ready_order(api, db, make_user, make_tour)
    staff = make_user(role=role)
    r = member_cancel(api, staff, order_id)
    assert (r.status_code, r.json()["message"]) == (403, DENIED), r.text
    assert order_status(db, order_id) == (0, {0})
