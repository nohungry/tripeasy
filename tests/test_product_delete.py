"""P6a Task 16：刪除商品（DELETE /admin/product）。交易式、被訂單／購物車／評論／秘境分享引用時 409、
可刪時整批刪乾淨，以及與加入購物車、收藏的兩種先後（spec §6.3、§13 第 5 點）。"""
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from conftest import _db_params, add_to_cart, auth_header, blocked_queries, wait_until_blocked_by
from dbfactory import insert

ADMIN = "/api/v1/admin/product"
FAV = "/api/v1/user/collection/info"
BLOCKED_MESSAGE = "行程已被訂單、購物車、評論或秘境分享引用，請改用下架"
NOT_FOUND = "查無此旅遊項目"


def _admin(make_user):
    return auth_header(make_user(role="admin"))


def _delete(api, headers, ids):
    return api.delete(ADMIN, headers=headers, json={"tour_ids": ids}, timeout=20)


def _count(db, table, tour_id) -> int:
    return db.execute(f"SELECT count(*) FROM {table} WHERE tour_id = %s", (tour_id,)).fetchone()[0]


def _assert_no_open_tx(tour_ids):
    """錯誤路徑回應之後立刻呼叫（先於任何其他 API 請求，避免後面的請求重用同一條 pool 連線而結束洩漏的交易）：
    用新連線對每個 tour FOR UPDATE NOWAIT，必須成功；再斷言沒有 idle in transaction 的 backend
    （含 'idle in transaction (aborted)'：40P01 之後交易已中止、鎖已放掉，但沒 ROLLBACK 的連線仍停在這個狀態）。
    controller 的錯誤路徑少了 ROLLBACK，連線帶著未結束的交易回到 pool，tour 鎖還在，NOWAIT 會丟 LockNotAvailable。"""
    probe = psycopg.connect(**_db_params())
    try:
        for tour_id in tour_ids:
            probe.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE NOWAIT", (tour_id,))
        idle = probe.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND state LIKE 'idle in transaction%' AND pid <> pg_backend_pid()"
        ).fetchone()[0]
        assert idle == 0, f"有 {idle} 條連線停在 idle in transaction（錯誤路徑沒有 ROLLBACK）"
    finally:
        probe.rollback()
        probe.close()


def _tour_with_children(db, make_tour, make_user, item):
    """建一個三類行程之一，並且每一張子表、favorite、notification 都有列。回傳 (tour, {表名: 該行程的列數})。"""
    user = make_user()
    if item == "travel":
        t = make_tour(item="travel", with_detail=True)
    else:
        t = make_tour(item=item, with_detail=False)
    tid = t["tour_id"]
    if item == "food":
        r = insert(db, "restaurant", tour_id=tid)
        insert(db, "restaurant_business", restaurant_id=r["restaurant_id"])
        insert(db, "restaurant_menu", restaurant_id=r["restaurant_id"])
    if item == "hotel":
        h = insert(db, "hotel", tour_id=tid, facility_desc="設施", food_desc="餐飲", room_desc="客房",
                   leisure_desc="休閒", traffic_desc="交通", other_desc="其他")
        insert(db, "hotel_room", hotel_id=h["hotel_id"])
        insert(db, "hotel_room", hotel_id=h["hotel_id"])
    insert(db, "favorite", user_id=user["user_id"], tour_id=tid)
    insert(db, "notification", tour_id=tid)
    return t


TREE_TABLES = ["tour_detail", "restaurant", "hotel", "favorite", "notification", "tour"]


def _tree_counts(db, tour_id) -> dict:
    """該行程所有相關表的列數（含間接子表）。"""
    c = {t: _count(db, t, tour_id) for t in TREE_TABLES}
    c["restaurant_business"] = db.execute(
        "SELECT count(*) FROM restaurant_business WHERE restaurant_id IN (SELECT restaurant_id FROM restaurant WHERE tour_id = %s)",
        (tour_id,),
    ).fetchone()[0]
    c["restaurant_menu"] = db.execute(
        "SELECT count(*) FROM restaurant_menu WHERE restaurant_id IN (SELECT restaurant_id FROM restaurant WHERE tour_id = %s)",
        (tour_id,),
    ).fetchone()[0]
    c["hotel_room"] = db.execute(
        "SELECT count(*) FROM hotel_room WHERE hotel_id IN (SELECT hotel_id FROM hotel WHERE tour_id = %s)", (tour_id,)
    ).fetchone()[0]
    return c


# ------------------------------------------------------------------ 擋：被引用時 409


def _make_reference(api, db, table, user, tour, make_order):
    if table == "order_item":
        make_order(user, tour["tour_id"])
    elif table == "cart_item":
        assert add_to_cart(api, user, tour).status_code == 201
    elif table == "review":
        insert(db, "review", user_id=user["user_id"], tour_id=tour["tour_id"], type="travel", rating=5)
    else:
        insert(db, "hidden_play", user_id=user["user_id"], tour_id=tour["tour_id"], title="p3 標題", content="內容")


@pytest.mark.parametrize("table", ["order_item", "cart_item", "review", "hidden_play"])
def test_delete_blocked_by(api, db, make_user, make_tour, make_order, table):
    admin = _admin(make_user)
    user = make_user()
    t = make_tour()  # travel，有 tour_detail
    _make_reference(api, db, table, user, t, make_order)
    r = _delete(api, admin, [t["tour_id"]])
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["message"] == BLOCKED_MESSAGE
    assert body["data"] == {"blocked": [{"tour_id": t["tour_id"], "reasons": [table]}]}
    _assert_no_open_tx([t["tour_id"]])
    assert _count(db, "tour", t["tour_id"]) == 1
    assert _count(db, "tour_detail", t["tour_id"]) == 1


def test_delete_blocked_reports_every_reason_in_fixed_order_and_sorted_by_tour(
    api, db, make_user, make_tour, make_order
):
    """多個行程各自多個原因：blocked 依 tour_id 遞增，reasons 依 order_item、cart_item、review、hidden_play 的固定順序。"""
    admin = _admin(make_user)
    user = make_user()
    a = make_tour(with_detail=False)
    b = make_tour(with_detail=False)
    for t in (a, b):
        insert(db, "hidden_play", user_id=user["user_id"], tour_id=t["tour_id"], title="p3 標題", content="內容")
        insert(db, "review", user_id=user["user_id"], tour_id=t["tour_id"], type="travel", rating=5)
        assert add_to_cart(api, user, t).status_code == 201
    make_order(user, a["tour_id"])
    r = _delete(api, admin, [b["tour_id"], a["tour_id"]])
    assert r.status_code == 409, r.text
    by_id = {a["tour_id"]: ["order_item", "cart_item", "review", "hidden_play"], b["tour_id"]: ["cart_item", "review", "hidden_play"]}
    assert r.json()["data"]["blocked"] == [{"tour_id": i, "reasons": by_id[i]} for i in sorted(by_id)]


# ------------------------------------------------------------------ 可刪：整批刪乾淨


def test_delete_removes_all_children(api, db, make_user, make_tour):
    admin = _admin(make_user)
    travel = _tour_with_children(db, make_tour, make_user, "travel")
    food = _tour_with_children(db, make_tour, make_user, "food")
    hotel = _tour_with_children(db, make_tour, make_user, "hotel")
    keep = _tour_with_children(db, make_tour, make_user, "hotel")  # 沒在這批裡，必須完全不動
    before_keep = _tree_counts(db, keep["tour_id"])
    for t in (travel, food, hotel):
        c = _tree_counts(db, t["tour_id"])
        assert c["tour"] == 1 and c["favorite"] == 1 and c["notification"] == 1, c
    assert _tree_counts(db, travel["tour_id"])["tour_detail"] == 1
    assert _tree_counts(db, food["tour_id"])["restaurant_business"] == 1
    assert _tree_counts(db, food["tour_id"])["restaurant_menu"] == 1
    assert _tree_counts(db, hotel["tour_id"])["hotel_room"] == 2

    r = _delete(api, admin, [travel["tour_id"], food["tour_id"], hotel["tour_id"]])
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "刪除成功"
    for t in (travel, food, hotel):
        assert set(_tree_counts(db, t["tour_id"]).values()) == {0}, (t["tour_id"], _tree_counts(db, t["tour_id"]))
    assert _tree_counts(db, keep["tour_id"]) == before_keep


def test_delete_tour_without_children_really_deletes(api, db, make_user, make_tour):
    admin = _admin(make_user)
    t = make_tour(with_detail=False)
    r = _delete(api, admin, [t["tour_id"]])
    assert r.status_code == 200, r.text
    assert _count(db, "tour", t["tour_id"]) == 0


def test_delete_duplicate_ids_is_200(api, db, make_user, make_tour):
    """同一個 id 傳兩次：鎖到的列數要和去重後的 id 數比，不是和陣列長度比。"""
    admin = _admin(make_user)
    t = make_tour(with_detail=False)
    r = _delete(api, admin, [t["tour_id"], t["tour_id"]])
    assert r.status_code == 200, r.text
    assert _count(db, "tour", t["tour_id"]) == 0


def test_delete_batch_all_or_nothing(api, db, make_user, make_tour):
    """兩個行程其中一個有購物車：409，兩個都在，可刪的那個連子資料、favorite、notification 都沒動。"""
    admin = _admin(make_user)
    user = make_user()
    clean = _tour_with_children(db, make_tour, make_user, "travel")
    blocked = make_tour()
    assert add_to_cart(api, user, blocked).status_code == 201
    before = _tree_counts(db, clean["tour_id"])
    r = _delete(api, admin, [clean["tour_id"], blocked["tour_id"]])
    assert r.status_code == 409, r.text
    assert [b["tour_id"] for b in r.json()["data"]["blocked"]] == [blocked["tour_id"]]
    _assert_no_open_tx([clean["tour_id"], blocked["tour_id"]])
    assert _tree_counts(db, clean["tour_id"]) == before
    assert _count(db, "tour", blocked["tour_id"]) == 1


def test_delete_unknown_id_is_404_and_nothing_deleted(api, db, make_user, make_tour):
    admin = _admin(make_user)
    t = _tour_with_children(db, make_tour, make_user, "travel")
    before = _tree_counts(db, t["tour_id"])
    r = _delete(api, admin, [t["tour_id"], str(uuid.uuid4())])
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "查無此項目"
    assert _tree_counts(db, t["tour_id"]) == before


@pytest.mark.parametrize(
    "body, message",
    [
        ({}, "「行程」為必填欄位"),
        ({"tour_ids": "x"}, "「行程」必須為 UUID 陣列"),
        ({"tour_ids": ["x"]}, "ID 格式不正確，需為 UUID 格式"),
        ({"tour_ids": []}, "「行程」至少需包含一個 UUID"),
    ],
)
def test_delete_validation_messages(api, make_user, body, message):
    r = api.delete(ADMIN, headers=_admin(make_user), json=body, timeout=20)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == message


# ------------------------------------------------------------------ 鎖


def test_delete_locks_tours_in_id_order(api, db, make_user, make_tour):
    """依 tour_id 遞增上鎖：請求卡在較大的 tour 時，較小的 tour 已被鎖住（拿掉 ORDER BY tour_id 必紅）。
    鑑別力依賴計畫：沒有 ORDER BY 時，只有走 Seq Scan 才會依實體順序先掃到較大 id 的列；若計畫改走 index 就不再有鑑別力。"""
    h = _admin(make_user)
    # 前提：d（較大 id）的實體位置（ctid）在 c（較小 id）之前，沒有 ORDER BY 時 Seq Scan 會先掃到 d 而卡住
    for _ in range(60):
        d = make_tour(with_detail=False)
        c = make_tour(with_detail=False)
        d_first = db.execute(
            "SELECT (SELECT ctid FROM tour WHERE tour_id = %s) < (SELECT ctid FROM tour WHERE tour_id = %s)",
            (d["tour_id"], c["tour_id"]),
        ).fetchone()[0]
        if d["tour_id"] > c["tour_id"] and d_first:
            break
    else:
        raise AssertionError("找不到 d.id > c.id 且 d 的 ctid 在 c 之前的組合")
    holder = psycopg.connect(**_db_params())
    probe = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE", (d["tour_id"],))
        future = pool.submit(_delete, api, h, [c["tour_id"], d["tour_id"]])
        wait_until_blocked_by(db, holder.info.backend_pid)
        blocked = blocked_queries(db, holder.info.backend_pid)
        assert any('FROM public."tour"' in q and q.rstrip().endswith("FOR UPDATE") for q in blocked), blocked
        try:
            probe.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR NO KEY UPDATE NOWAIT", (c["tour_id"],))
            locked = False
        except psycopg.errors.LockNotAvailable:
            locked = True
        probe.rollback()
        holder.rollback()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        probe.rollback()
        holder.close()
        probe.close()
        pool.shutdown(wait=False)
    assert locked, "較小 id 的 tour 沒有先被鎖住"
    assert r.status_code == 200, r.text


def test_delete_row_gone_while_waiting_is_404_and_nothing_changes(api, db, make_user, make_tour):
    """鎖後筆數檢查：holder 未提交地刪掉其中一個 tour，請求卡在 tour 的 FOR UPDATE；提交後回 404，
    另一個 tour 與它的子資料都不變，而且錯誤路徑已 ROLLBACK（tour 鎖沒有留在 pool 連線上）。"""
    h = _admin(make_user)
    a = _tour_with_children(db, make_tour, make_user, "travel")
    b = make_tour(with_detail=False)
    before = _tree_counts(db, a["tour_id"])
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("DELETE FROM tour WHERE tour_id = %s", (b["tour_id"],))
        future = pool.submit(_delete, api, h, [a["tour_id"], b["tour_id"]])
        wait_until_blocked_by(db, holder.info.backend_pid)
        blocked = blocked_queries(db, holder.info.backend_pid)
        assert any('FROM public."tour"' in q and q.rstrip().endswith("FOR UPDATE") for q in blocked), blocked
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "查無此項目"
    _assert_no_open_tx([a["tour_id"]])
    assert _tree_counts(db, a["tour_id"]) == before


def test_delete_holds_tour_lock_while_deleting_children(api, db, make_user, make_tour):
    """交易的證據（拿掉 BEGIN/COMMIT 必紅）：引用檢查通過之後、刪除子表時被擋住，tour 的鎖仍在。
    holder 鎖住該行程的 favorite 列，刪除卡在 DELETE favorite；此時另一條連線對該 tour 取 FOR KEY SHARE NOWAIT
    （等同加入購物車 INSERT cart_item 的 FK 檢查）必須失敗，否則「檢查引用」到「刪除」之間可以插入 cart_item。
    holder 不寫 cart_item（對正確實作那會是真的死結）。放開後 200，全部刪光。"""
    h = _admin(make_user)
    t = _tour_with_children(db, make_tour, make_user, "travel")
    holder = psycopg.connect(**_db_params())
    probe = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM favorite WHERE tour_id = %s FOR UPDATE", (t["tour_id"],))
        future = pool.submit(_delete, api, h, [t["tour_id"]])
        wait_until_blocked_by(db, holder.info.backend_pid)
        blocked = blocked_queries(db, holder.info.backend_pid)
        assert any(q.lstrip().startswith("DELETE FROM public.\"favorite\"") for q in blocked), blocked
        try:
            probe.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR KEY SHARE NOWAIT", (t["tour_id"],))
            tour_locked = False
        except psycopg.errors.LockNotAvailable:
            tour_locked = True
        probe.rollback()
        # 卡住時尚未刪到的子資料都還在（單一交易，沒有逐句提交的中間狀態）
        mid = _tree_counts(db, t["tour_id"])
        holder.rollback()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        probe.rollback()
        holder.close()
        probe.close()
        pool.shutdown(wait=False)
    assert tour_locked, "刪除子表時 tour 的鎖已經放掉（沒有交易）：引用檢查之後仍可插入 cart_item"
    assert mid["tour"] == 1 and mid["tour_detail"] == 1 and mid["favorite"] == 1 and mid["notification"] == 1, mid
    assert r.status_code == 200, r.text
    assert set(_tree_counts(db, t["tour_id"]).values()) == {0}


def test_delete_deadlock_victim_rolls_back_connection(api, db, make_user, make_tour):
    """catch 內的 ROLLBACK（拿掉必紅）：刪除在 DELETE favorite 被 holder 的列鎖擋住（此時已持有 tour 的 FOR UPDATE），
    holder 再對該 tour 取 FOR KEY SHARE，形成死結（40P01）。holder 的 deadlock_timeout 設得比 API 長，
    API 那一側先到期、先偵測到環，所以被挑中的是 API。回應 500（40P01 不是 23503，走 next(error)）；
    交易已中止、鎖已放掉，但沒有 ROLLBACK 的連線會停在 idle in transaction (aborted) 回到 pool。
    決定性依賴 API 連線的預設 deadlock_timeout（1s）遠小於 holder 的 15s，holder 在 API 卡住後馬上取 KEY SHARE。
    `SET deadlock_timeout` 需要 DB 角色是 superuser；權限不足時會直接報錯，不會假綠。"""
    h = _admin(make_user)
    t = _tour_with_children(db, make_tour, make_user, "travel")
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        holder.execute("SET deadlock_timeout = '15s'")
        holder.execute("SELECT 1 FROM favorite WHERE tour_id = %s FOR UPDATE", (t["tour_id"],))
        future = pool.submit(_delete, api, h, [t["tour_id"]])
        wait_until_blocked_by(db, holder.info.backend_pid)
        blocked = blocked_queries(db, holder.info.backend_pid)
        assert any(q.lstrip().startswith("DELETE FROM public.\"favorite\"") for q in blocked), blocked

        def holder_wants_tour():
            try:
                holder.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR KEY SHARE", (t["tour_id"],))
                return "holder OK"
            except psycopg.errors.DeadlockDetected:
                return "holder 40P01"

        holder_result = pool.submit(holder_wants_tour).result(timeout=30)
        holder.rollback()
        r = future.result(timeout=30)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert holder_result == "holder OK", f"被挑中的應該是 API 那一側：{holder_result}"
    assert r.status_code == 500, r.text
    _assert_no_open_tx([t["tour_id"]])
    assert _tree_counts(db, t["tour_id"])["tour"] == 1


# ------------------------------------------------------------------ 併發：與加入購物車、收藏的兩種先後


def test_cart_first_then_delete_is_409(api, db, make_user, make_tour):
    """購物車先寫入（未提交）：刪除卡在 tour 的 FOR UPDATE（等購物車 INSERT 的 FK KEY SHARE），提交後看到 cart_item → 409。"""
    admin = _admin(make_user)
    user = make_user()
    t = make_tour()
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        cart = insert(holder, "cart", user_id=user["user_id"])
        insert(holder, "cart_item", cart_id=cart["cart_id"], tour_id=t["tour_id"])
        future = pool.submit(_delete, api, admin, [t["tour_id"]])
        wait_until_blocked_by(db, holder.info.backend_pid)
        blocked = blocked_queries(db, holder.info.backend_pid)
        assert any('FROM public."tour"' in q and q.rstrip().endswith("FOR UPDATE") for q in blocked), blocked
        assert _count(db, "tour_detail", t["tour_id"]) == 1
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 409, r.text
    assert r.json()["data"]["blocked"] == [{"tour_id": t["tour_id"], "reasons": ["cart_item"]}]
    _assert_no_open_tx([t["tour_id"]])
    assert _count(db, "tour", t["tour_id"]) == 1
    assert _count(db, "tour_detail", t["tour_id"]) == 1


def _holder_deletes_tour(holder, tour_id):
    """holder 扮演刪除方：鎖住 tour、刪子資料與 tour，不提交。"""
    holder.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE", (tour_id,))
    holder.execute("DELETE FROM tour_detail WHERE tour_id = %s", (tour_id,))
    holder.execute("DELETE FROM tour WHERE tour_id = %s", (tour_id,))


def test_delete_first_then_cart_is_404(api, db, make_user, make_tour):
    """刪除先鎖住 tour（未提交）：加入購物車卡在 cart_item INSERT 的 FK 檢查，提交後 23503 → 404，不是 500。"""
    user = make_user()
    t = make_tour()
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        _holder_deletes_tour(holder, t["tour_id"])
        future = pool.submit(add_to_cart, api, user, t)
        wait_until_blocked_by(db, holder.info.backend_pid)
        blocked = blocked_queries(db, holder.info.backend_pid)
        assert any('INSERT INTO public."cart_item"' in q for q in blocked), blocked
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 404, r.text
    assert r.json()["message"] == NOT_FOUND
    idle = db.execute(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND state = 'idle in transaction'"
    ).fetchone()[0]
    assert idle == 0, "加入購物車的錯誤路徑沒有 ROLLBACK"
    assert db.execute(
        "SELECT count(*) FROM cart_item ci JOIN cart c USING (cart_id) WHERE c.user_id = %s", (user["user_id"],)
    ).fetchone()[0] == 0


def test_delete_first_then_favorite_is_404(api, db, make_user, make_tour):
    """刪除先鎖住 tour（未提交）：收藏卡在 favorite INSERT 的 FK 檢查，提交後 23503 → 404 `查無此旅遊項目`，不是 500。"""
    user = make_user()
    t = make_tour()
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        _holder_deletes_tour(holder, t["tour_id"])
        future = pool.submit(lambda: api.post(f"{FAV}/{t['tour_id']}", headers=auth_header(user), timeout=20))
        wait_until_blocked_by(db, holder.info.backend_pid)
        blocked = blocked_queries(db, holder.info.backend_pid)
        assert any('INSERT INTO public."favorite"' in q for q in blocked), blocked
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 404, r.text
    assert r.json()["message"] == NOT_FOUND
    assert db.execute("SELECT count(*) FROM favorite WHERE user_id = %s", (user["user_id"],)).fetchone()[0] == 0
