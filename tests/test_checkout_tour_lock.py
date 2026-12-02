"""P6a Task 14 fix round 4／5／6：結帳在取消舊單之後、依 tour_id 順序先鎖行程（KEY SHARE），不與上下架（FOR UPDATE）成環；只建預鎖過的行程。"""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg

from conftest import (
    CART_API,
    CHECKOUT_API,
    _db_params,
    add_to_cart,
    auth_header,
    blocked_queries,
    checkout,
    delete_tour,
    reversed_physical_order,
    wait_until_blocked_by,
)

STATUS = "/api/v1/admin/product/status"


def _make_pair_with_x_before_y(db, make_tour, with_smaller):
    """建 X、Y（Y 的 tour_id 較小），並滿足 ctid 前提：X（id 較大）的實體位置排在 Y 前面。

    沒有 ORDER BY 時 Seq Scan 依實體順序，會先鎖 X，預鎖順序才會暴露。重建邏輯在 conftest.reversed_physical_order。
    """

    def build():
        n = 3 if with_smaller else 2
        return sorted([make_tour() for _ in range(n)], key=lambda t: uuid.UUID(str(t["tour_id"])))

    made = reversed_physical_order(
        db, "tour", "tour_id", build,
        ids_of=lambda ts: [t["tour_id"] for t in ts[-2:]],  # 只比對較大的兩個（Y、X）
        discard=lambda ts: [delete_tour(db, t["tour_id"]) for t in ts],
    )
    z = made[0] if with_smaller else None  # 最小的只建不加入購物車，給「結帳期間才加入」的測試用
    y, x = made[-2:]
    return x, y, z


def _setup(api, db, make_user, make_tour, with_smaller=False):
    """建 X、Y 兩個行程（Y 的 tour_id 較小，且 X 的實體位置在前），購物車兩筆的 cart_item_id 排序為 X 先、Y 後（與 tour_id 相反）。"""
    user = make_user()
    x, y, z = _make_pair_with_x_before_y(db, make_tour, with_smaller)
    for t in (x, y):
        assert add_to_cart(api, user, t).status_code == 201
    cart_id = db.execute("SELECT cart_id FROM cart WHERE user_id = %s", (user["user_id"],)).fetchone()[0]
    base = uuid.uuid4().hex[:24]
    for n, t in ((1, x), (2, y)):  # cart_item_id 是隨機 uuid，固定它才能控制 INSERT 順序
        db.execute(
            "UPDATE cart_item SET cart_item_id = %s WHERE cart_id = %s AND tour_id = %s",
            (str(uuid.UUID(f"{base}0000000{n}")), cart_id, t["tour_id"]),
        )
    return (user, cart_id, x, y, z) if with_smaller else (user, cart_id, x, y)


def test_checkout_prelocks_tours_in_id_order_before_inserting_items(api, db, make_user, make_tour):
    user, cart_id, x, y = _setup(api, db, make_user, make_tour)
    holder = psycopg.connect(**_db_params())  # 扮演上下架：持有 Y 的 FOR UPDATE，不提交
    probe = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE", (y["tour_id"],))
        fut = pool.submit(
            api.post, f"{CHECKOUT_API}/order/{cart_id}", headers=auth_header(user), timeout=30
        )
        wait_until_blocked_by(db, holder.info.backend_pid)
        queries = blocked_queries(db, holder.info.backend_pid)
        assert any(
            'FROM public."tour"' in q and q.rstrip().endswith("FOR KEY SHARE") for q in queries
        ), queries
        # X 的鎖還沒被結帳拿走（預鎖依 tour_id 由小到大，卡在 Y 時還沒輪到 X）
        probe.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE NOWAIT", (x["tour_id"],))
        probe.rollback()
        assert not fut.done()
        holder.commit()
        r = fut.result(timeout=30)
        assert r.status_code == 200, r.text
    finally:
        holder.rollback()
        probe.rollback()
        holder.close()
        probe.close()
        pool.shutdown(wait=False)
    n = db.execute("SELECT count(*) FROM order_item WHERE order_id = %s", (r.json()["data"]["order_id"],)).fetchone()[0]
    assert n == 2


def test_checkout_returns_409_when_toggle_off_wins_the_prelock(api, db, make_user, make_tour):
    """下架先到（holder 已 FOR UPDATE 並把 Y 下架、未提交）：結帳卡在預鎖，提交後讀到新狀態回 409，沒有建單。"""
    user, cart_id, x, y = _setup(api, db, make_user, make_tour)
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE", (y["tour_id"],))
        holder.execute("UPDATE tour SET status = 2 WHERE tour_id = %s", (y["tour_id"],))
        fut = pool.submit(
            api.post, f"{CHECKOUT_API}/order/{cart_id}", headers=auth_header(user), timeout=30
        )
        wait_until_blocked_by(db, holder.info.backend_pid)
        queries = blocked_queries(db, holder.info.backend_pid)
        assert any(
            'FROM public."tour"' in q and q.rstrip().endswith("FOR KEY SHARE") for q in queries
        ), queries
        assert not fut.done()
        holder.commit()
        r = fut.result(timeout=30)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 409, r.text
    assert r.json()["message"] == "購物車中有已下架或已過出發日的項目，請移除後再結帳"
    assert db.execute("SELECT count(*) FROM orders WHERE user_id = %s", (user["user_id"],)).fetchone()[0] == 0
    assert (
        db.execute(
            "SELECT count(*) FROM order_item oi JOIN orders o USING (order_id) WHERE o.user_id = %s", (user["user_id"],)
        ).fetchone()[0]
        == 0
    )


def test_checkout_only_orders_prelocked_tours_when_cart_gains_item_meanwhile(api, db, make_user, make_tour):
    """結帳卡在預鎖時才加入購物車的行程 Z（id 比預鎖集合小）：加入不被擋，但不進這張訂單，仍留在購物車。"""
    user, cart_id, x, y, z = _setup(api, db, make_user, make_tour, with_smaller=True)  # Z 的 id 比 X、Y 都小
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE", (y["tour_id"],))
        fut = pool.submit(
            api.post, f"{CHECKOUT_API}/order/{cart_id}", headers=auth_header(user), timeout=30
        )
        wait_until_blocked_by(db, holder.info.backend_pid)
        queries = blocked_queries(db, holder.info.backend_pid)
        assert any(
            'FROM public."tour"' in q and q.rstrip().endswith("FOR KEY SHARE") for q in queries
        ), queries
        assert add_to_cart(api, user, z).status_code == 201  # 結帳不持有 cart 列鎖，加入不會被擋
        assert not fut.done()
        holder.commit()
        r = fut.result(timeout=30)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 200, r.text
    prices = {str(t["tour_id"]): db.execute("SELECT price FROM tour WHERE tour_id = %s", (t["tour_id"],)).fetchone()[0] for t in (x, y, z)}
    assert r.json()["data"]["total_price"] == prices[str(x["tour_id"])] + prices[str(y["tour_id"])]  # 不含 Z
    order_id = r.json()["data"]["order_id"]
    ordered = {str(row[0]) for row in db.execute("SELECT tour_id FROM order_item WHERE order_id = %s", (order_id,))}
    assert ordered == {str(x["tour_id"]), str(y["tour_id"])}
    in_cart = {str(row[0]) for row in db.execute("SELECT tour_id FROM cart_item WHERE cart_id = %s", (cart_id,))}
    assert str(z["tour_id"]) in in_cart  # 回歸守護：結帳不清購物車，Z 仍在


def test_checkout_holds_no_tour_lock_while_waiting_for_orders(api, db, make_user, make_tour):
    """結帳在 cancelPendingOrders 等舊單的 orders 鎖時，還沒拿任何 tour 鎖（預鎖在取消舊單之後，user → orders → tour）。

    預鎖若被移回 cancelPendingOrders 之前（M25），結帳會持有 tour 的 KEY SHARE 再等 orders，此測試的 FOR UPDATE NOWAIT 探針會失敗。
    """
    user = make_user()
    x, y = make_tour(), make_tour()
    old = checkout(api, user, [x, y])  # 留下未付款舊單 O1；x、y 仍在購物車
    cart_id = db.execute("SELECT cart_id FROM cart WHERE user_id = %s", (user["user_id"],)).fetchone()[0]
    holder = psycopg.connect(**_db_params())  # 扮演 notify／取消：持有舊單的 orders 列鎖，不提交
    probe = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM orders WHERE order_id = %s FOR UPDATE", (old,))
        fut = pool.submit(api.post, f"{CHECKOUT_API}/order/{cart_id}", headers=auth_header(user), timeout=30)
        wait_until_blocked_by(db, holder.info.backend_pid)
        queries = blocked_queries(db, holder.info.backend_pid)
        assert any('FROM public."orders"' in q and q.rstrip().endswith("FOR UPDATE") for q in queries), queries
        for t in (x, y):  # 購物車內每個 tour 都還沒被結帳鎖住（KEY SHARE 與 FOR UPDATE 互斥，持有的話 NOWAIT 會失敗）
            probe.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE NOWAIT", (t["tour_id"],))
            probe.rollback()
        assert not fut.done()
        holder.commit()
        r = fut.result(timeout=30)
        assert r.status_code == 200, r.text
    finally:
        holder.rollback()
        probe.rollback()
        holder.close()
        probe.close()
        pool.shutdown(wait=False)
    assert db.execute("SELECT payment_status FROM orders WHERE order_id = %s", (old,)).fetchone()[0] == 2


def test_checkout_empty_cart_400_rolls_back_cancelled_pending_order(api, db, make_user, make_tour):
    """預鎖前已取消舊單，之後才發現購物車是空的而回 400：ROLLBACK 要把取消一併回滾，舊單仍是 -1。"""
    user = make_user()
    old = checkout(api, user, [make_tour()])
    cart_id = db.execute("SELECT cart_id FROM cart WHERE user_id = %s", (user["user_id"],)).fetchone()[0]
    item_id = db.execute("SELECT cart_item_id FROM cart_item WHERE cart_id = %s", (cart_id,)).fetchone()[0]
    r = api.delete(f"{CART_API}/{item_id}", headers=auth_header(user), timeout=5)
    assert r.status_code == 200, r.text
    r = api.post(f"{CHECKOUT_API}/order/{cart_id}", headers=auth_header(user), timeout=5)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "購物車沒有項目"
    assert db.execute("SELECT payment_status FROM orders WHERE order_id = %s", (old,)).fetchone()[0] == -1
    assert (
        db.execute("SELECT count(*) FROM orders WHERE user_id = %s", (user["user_id"],)).fetchone()[0] == 1
    )


def test_checkout_and_multi_tour_status_toggle_concurrently_no_500(api, db, make_user, make_tour):
    admin = make_user(role="admin")
    headers = auth_header(admin)
    for round_no in range(8):
        user, cart_id, x, y = _setup(api, db, make_user, make_tour)
        barrier = threading.Barrier(2)

        def send_status():
            barrier.wait(timeout=10)
            return api.patch(
                STATUS, headers=headers, json={"tour_ids": [x["tour_id"], y["tour_id"]], "tour_status": "2"}, timeout=30
            )

        def send_checkout():
            barrier.wait(timeout=10)
            return api.post(f"{CHECKOUT_API}/order/{cart_id}", headers=auth_header(user), timeout=30)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_status, f_checkout = pool.submit(send_status), pool.submit(send_checkout)
            r_status, r_checkout = f_status.result(), f_checkout.result()
        assert r_status.status_code == 200, (round_no, r_status.status_code, r_status.text)
        assert r_checkout.status_code in (200, 409), (round_no, r_checkout.status_code, r_checkout.text)
        states = {r[0] for r in db.execute("SELECT status FROM tour WHERE tour_id IN (%s, %s)", (x["tour_id"], y["tour_id"]))}
        assert states == {2}, (round_no, states)
        items = db.execute(
            "SELECT count(*) FROM order_item oi JOIN orders o USING (order_id) WHERE o.user_id = %s", (user["user_id"],)
        ).fetchone()[0]
        assert items == (2 if r_checkout.status_code == 200 else 0), (round_no, items, r_checkout.status_code)
