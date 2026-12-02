"""P6a Task 14 fix round 4：結帳建單前依 tour_id 順序先鎖行程（KEY SHARE），不與上下架（FOR UPDATE）成環。"""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg

from conftest import CHECKOUT_API, _db_params, add_to_cart, auth_header, wait_until_blocked_by

STATUS = "/api/v1/admin/product/status"


def _setup(api, db, make_user, make_tour):
    """建 X、Y 兩個行程（Y 的 tour_id 較小），購物車兩筆的 cart_item_id 排序為 X 先、Y 後（與 tour_id 相反）。"""
    user = make_user()
    a, b = make_tour(), make_tour()
    y, x = sorted([a, b], key=lambda t: uuid.UUID(str(t["tour_id"])))
    for t in (x, y):
        assert add_to_cart(api, user, t).status_code == 201
    cart_id = db.execute("SELECT cart_id FROM cart WHERE user_id = %s", (user["user_id"],)).fetchone()[0]
    base = uuid.uuid4().hex[:24]
    for n, t in ((1, x), (2, y)):  # cart_item_id 是隨機 uuid，固定它才能控制 INSERT 順序
        db.execute(
            "UPDATE cart_item SET cart_item_id = %s WHERE cart_id = %s AND tour_id = %s",
            (str(uuid.UUID(f"{base}0000000{n}")), cart_id, t["tour_id"]),
        )
    return user, cart_id, x, y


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
        queries = [
            r[0]
            for r in db.execute(
                "SELECT query FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND %s = ANY(pg_blocking_pids(pid))",
                (holder.info.backend_pid,),
            )
        ]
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
