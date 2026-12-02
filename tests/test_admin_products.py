"""P6a Task 14：後台商品列表（總數、排序、日期、LIKE 跳脫）、上下架（訊息、交易、鎖）、詳情（菜單、房型編號）。"""
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from conftest import _db_params, auth_header, wait_until_blocked_by, TEST_TOUR_PREFIX
from dbfactory import insert

ADMIN = "/api/v1/admin/product"
STATUS = f"{ADMIN}/status"


def _admin(make_user):
    return auth_header(make_user(role="admin"))


def _tag() -> str:
    return uuid.uuid4().hex[:8]


def _tours(make_tour, tag, n, suffix=""):
    return [make_tour(title=f"{TEST_TOUR_PREFIX}{tag}-{i}{suffix}") for i in range(n)]


def _list(api, headers, **params):
    r = api.get(ADMIN, headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _status_of(db, tour_id):
    return db.execute("SELECT status FROM tour WHERE tour_id = %s", (tour_id,)).fetchone()[0]


def _wait_done(future, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if future.done():
            return True
        time.sleep(0.05)
    return False


def _patch_status(api, headers, ids, status):
    return api.patch(STATUS, headers=headers, json={"tour_ids": ids, "tour_status": status}, timeout=20)


def _physical_order_reversed(db, table, pk, ids):
    """實體順序（ctid 遞增）是否等於 id 由大到小，即與 id 排序相反（沒有 id tie-break 時才會暴露）。"""
    rows = db.execute(
        f"SELECT {pk}::text FROM {table} WHERE {pk}::text = ANY(%s) ORDER BY ctid", ([str(i) for i in ids],)
    ).fetchall()
    return [r[0] for r in rows] == sorted((str(i) for i in ids), reverse=True)


def _reverse_physical_order(db, table, pk, ids, created="'2026-01-01 00:00:00+00'"):
    """created_at 全部相同，並依 id 由大到小 UPDATE，讓實體順序與 id 排序相反。

    新版本的位置受頁面空間與 pruning 影響，單次 UPDATE 不保證；重做到 ctid 前提成立，達不到就失敗，不默默放行。
    """
    for _ in range(20):
        for i in sorted(ids, reverse=True):
            db.execute(f"UPDATE {table} SET created_at = {created} WHERE {pk} = %s", (i,))
        if _physical_order_reversed(db, table, pk, ids):
            return
    raise AssertionError(f"{table} 的實體順序無法與 {pk} 排序相反")


# ------------------------------------------------------------------ 列表


def test_list_has_total_and_stable_order(api, db, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    tours = _tours(make_tour, tag, 3)
    # 讓實體順序與 tour_id 排序相反且 created_at 全部相同；沒有主鍵 tie-break 時，同值列會依實體順序輸出
    _reverse_physical_order(db, "tour", "tour_id", [t["tour_id"] for t in tours])
    expected = sorted(t["tour_id"] for t in tours)
    p1 = _list(api, h, keyword=tag, page=1, limit=2)
    p2 = _list(api, h, keyword=tag, page=2, limit=2)
    assert p1["total"] == 3
    assert p2["total"] == 3
    got = [r["旅遊編號"] for r in p1["data"]] + [r["旅遊編號"] for r in p2["data"]]
    assert got == expected


def test_list_keyword_percent_is_literal(api, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    literal = make_tour(title=f"{TEST_TOUR_PREFIX}{tag}-50%off")
    make_tour(title=f"{TEST_TOUR_PREFIX}{tag}-50xxoff")
    d = _list(api, h, keyword=f"{tag}-50%off")
    assert d["total"] == 1
    assert [r["旅遊編號"] for r in d["data"]] == [literal["tour_id"]]


def test_list_keyword_underscore_is_literal(api, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    literal = make_tour(title=f"{TEST_TOUR_PREFIX}{tag}-a_b")
    make_tour(title=f"{TEST_TOUR_PREFIX}{tag}-axb")
    d = _list(api, h, keyword=f"{tag}-a_b")
    assert [r["旅遊編號"] for r in d["data"]] == [literal["tour_id"]]


def test_admin_products_page_past_end_keeps_total(api, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    _tours(make_tour, tag, 3)
    d = _list(api, h, keyword=tag, page=5, limit=2)
    assert d["data"] == []
    assert d["total"] == 3


def test_list_create_date_matches_day(api, db, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    (t,) = _tours(make_tour, tag, 1)
    db.execute(
        "UPDATE tour SET created_at = (current_date + time '10:00') AT TIME ZONE 'Asia/Taipei' WHERE tour_id = %s",
        (t["tour_id"],),
    )
    day = db.execute("SELECT current_date").fetchone()[0].isoformat()
    d = _list(api, h, keyword=tag, create_date=day)
    assert d["total"] == 1
    assert d["data"][0]["旅遊編號"] == t["tour_id"]


def test_admin_products_create_date_uses_taipei_day(api, db, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    (t,) = _tours(make_tour, tag, 1)
    # UTC 3/10 20:00 = 台北 3/11 04:00
    db.execute("UPDATE tour SET created_at = '2026-03-10 20:00:00+00' WHERE tour_id = %s", (t["tour_id"],))
    assert _list(api, h, keyword=tag, create_date="2026-03-11")["total"] == 1
    assert _list(api, h, keyword=tag, create_date="2026-03-10")["total"] == 0


def test_list_params_validation_messages(api, make_user):
    h = _admin(make_user)
    r = api.get(ADMIN, headers=h, params={"create_date": "2026-13-01"})
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "「建立日期」必須是 YYYY-MM-DD 的合法日期"
    r = api.get(ADMIN, headers=h, params={"status": "9"})
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "「上下架狀態」不是系統提供的選項"


def test_list_accepts_current_params_and_default_limit(api, make_user):
    h = _admin(make_user)
    d = _list(api, h, status="1", country="不存在的國家", region="不存在的地區", lang="zh-TW", foo="bar")
    assert d["data"] == [] and d["total"] == 0  # country、region 是現行參數，不被拒也不被丟掉
    d = _list(api, h)
    assert len(d["data"]) <= 10
    assert d["total"] >= len(d["data"])


def test_list_default_limit_is_10(api, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    _tours(make_tour, tag, 11)
    d = _list(api, h, keyword=tag)  # 不帶 limit：validator fork 的預設 10（pagingSchema 預設是 4）
    assert len(d["data"]) == 10
    assert d["total"] == 11


def test_list_limit_upper_bound(api, make_user):
    h = _admin(make_user)
    assert api.get(ADMIN, headers=h, params={"limit": 50}).status_code == 200
    r = api.get(ADMIN, headers=h, params={"limit": 51})
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "「每頁筆數」不可超過 50", r.text


def test_list_keyword_length_boundary(api, make_user):
    h = _admin(make_user)
    r = api.get(ADMIN, headers=h, params={"keyword": "a" * 101})
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "「關鍵字」最長 100 字"
    # 前後空白會先 trim，trim 後恰好 100 字可通過
    r = api.get(ADMIN, headers=h, params={"keyword": "  " + "a" * 100 + "  "})
    assert r.status_code == 200, r.text


def test_list_country_and_region_filter_independently(api, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    _tours(make_tour, tag, 1)  # make_tour 的 country／region 為「測試國」「測試區」
    assert _list(api, h, keyword=tag, country="測試國", region="測試區")["total"] == 1
    assert _list(api, h, keyword=tag, country="測試國", region="不存在的地區")["total"] == 0  # 只有 region 篩到 0
    assert _list(api, h, keyword=tag, country="不存在的國家", region="測試區")["total"] == 0  # 只有 country 篩到 0


def test_list_primary_sort_is_created_at_desc(api, db, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    tours = _tours(make_tour, tag, 3)
    ids = sorted(t["tour_id"] for t in tours)
    # id 越大 created_at 越新：DESC 的結果與 id 遞增順序相反
    for n, i in enumerate(ids):
        db.execute("UPDATE tour SET created_at = %s WHERE tour_id = %s", (f"2026-01-0{n + 1} 00:00:00+00", i))
    d = _list(api, h, keyword=tag)
    assert [r["旅遊編號"] for r in d["data"]] == list(reversed(ids))


# ------------------------------------------------------------------ 上下架


def test_status_unpublish_message(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(status=1)
    r = _patch_status(api, h, [t["tour_id"]], "2")
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "下架成功"
    assert _status_of(db, t["tour_id"]) == 2


def test_status_publish_message(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(status=2)
    r = _patch_status(api, h, [t["tour_id"]], "1")
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "上架成功"
    assert _status_of(db, t["tour_id"]) == 1


def test_status_is_atomic(api, db, make_user, make_tour):
    """回歸測試（一開始就綠：middleware 先擋下不存在的 id）；真正的原子性由下面的 holder 測試鑑別。"""
    h = _admin(make_user)
    t = make_tour(status=1)
    r = _patch_status(api, h, [t["tour_id"], str(uuid.uuid4())], "2")
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "查無此項目"
    assert _status_of(db, t["tour_id"]) == 1


def test_status_updates_updated_at(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(status=1)
    db.execute("UPDATE tour SET updated_at = '2020-01-01+00' WHERE tour_id = %s", (t["tour_id"],))
    assert _patch_status(api, h, [t["tour_id"]], "2").status_code == 200
    (fresh,) = db.execute(
        "SELECT updated_at > now() - interval '1 minute' FROM tour WHERE tour_id = %s", (t["tour_id"],)
    ).fetchone()
    assert fresh


def test_status_duplicate_ids_ok(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(status=1)
    r = _patch_status(api, h, [t["tour_id"], t["tour_id"]], "2")
    assert r.status_code == 200, r.text
    assert _status_of(db, t["tour_id"]) == 2


def test_status_updates_all_rows_in_one_transaction(api, db, make_user, make_tour):
    """有交易的鑑別力：兩列由同一個交易更新，xmin 只有一種（逐筆自動提交會是兩種）。"""
    h = _admin(make_user)
    a = make_tour(status=1, with_detail=False)
    b = make_tour(status=1, with_detail=False)
    assert _patch_status(api, h, [a["tour_id"], b["tour_id"]], "2").status_code == 200
    (n,) = db.execute(
        "SELECT count(DISTINCT xmin::text) FROM tour WHERE tour_id IN (%s, %s)", (a["tour_id"], b["tour_id"])
    ).fetchone()
    assert n == 1


def _blocked_queries(db, pid):
    return [
        q for (q,) in db.execute("SELECT query FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))", (pid,))
    ]


@pytest.mark.parametrize("holder_lock", ["FOR NO KEY UPDATE", "FOR UPDATE"])
def test_status_waits_on_tour_lock_then_succeeds(api, db, make_user, make_tour, holder_lock):
    """holder 持有該 tour 的鎖（FOR UPDATE 模擬 Task 16 之後的刪除）不提交：請求卡在本 Task 的鎖語句，提交後成功。"""
    h = _admin(make_user)
    t = make_tour(status=1)
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute(f"SELECT 1 FROM tour WHERE tour_id = %s {holder_lock}", (t["tour_id"],))
        future = pool.submit(_patch_status, api, h, [t["tour_id"]], "2")
        wait_until_blocked_by(db, holder.info.backend_pid)
        assert not future.done()
        blocked = _blocked_queries(db, holder.info.backend_pid)
        assert any('FROM public."tour"' in q and q.rstrip().endswith("FOR UPDATE") for q in blocked), blocked
        assert _status_of(db, t["tour_id"]) == 1
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 200, r.text
    assert _status_of(db, t["tour_id"]) == 2


def test_status_waits_for_key_share_holder(api, db, make_user, make_tour):
    """互斥：子表 FK 檢查取的 FOR KEY SHARE（holder 模擬）與上下架的 FOR UPDATE 互斥，只會排隊；holder 提交後成功。"""
    h = _admin(make_user)
    t = make_tour(status=1)
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR KEY SHARE", (t["tour_id"],))
        future = pool.submit(_patch_status, api, h, [t["tour_id"]], "2")
        wait_until_blocked_by(db, holder.info.backend_pid)
        assert not future.done()
        blocked = _blocked_queries(db, holder.info.backend_pid)
        assert any('FROM public."tour"' in q and q.rstrip().endswith("FOR UPDATE") for q in blocked), blocked
        assert _status_of(db, t["tour_id"]) == 1
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 200, r.text
    assert _status_of(db, t["tour_id"]) == 2


def test_status_locks_tours_in_id_order(api, db, make_user, make_tour):
    """依 tour_id 遞增順序上鎖：請求卡在較大的 tour 時，較小的 tour 已被鎖住（拿掉 ORDER BY tour_id 必紅）。"""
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
        future = pool.submit(_patch_status, api, h, [c["tour_id"], d["tour_id"]], "2")
        wait_until_blocked_by(db, holder.info.backend_pid)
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


def test_status_row_deleted_while_waiting_is_404_and_nothing_changes(api, db, make_user, make_tour):
    """鎖後列數檢查：holder 未提交地刪掉其中一個 tour，請求卡在鎖上；提交後回 404，另一個 tour 不變。"""
    h = _admin(make_user)
    a = make_tour(status=1, with_detail=False)
    b = make_tour(status=1, with_detail=False)
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("DELETE FROM tour WHERE tour_id = %s", (b["tour_id"],))
        future = pool.submit(_patch_status, api, h, [a["tour_id"], b["tour_id"]], "2")
        wait_until_blocked_by(db, holder.info.backend_pid)
        blocked = _blocked_queries(db, holder.info.backend_pid)
        assert any('FROM public."tour"' in q and q.rstrip().endswith("FOR UPDATE") for q in blocked), blocked
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "查無此項目"
    assert _status_of(db, a["tour_id"]) == 1


# ------------------------------------------------------------------ 詳情


def _detail(api, headers, tour_id):
    r = api.get(f"{ADMIN}/{tour_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_detail_food_link_url(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(item="food", with_detail=False)
    url = f"https://restaurant.example.com/{_tag()}"
    insert(db, "restaurant", tour_id=t["tour_id"], website_url=url)
    assert _detail(api, h, t["tour_id"])["food"]["link_url"] == url


def test_detail_has_menu_and_room_ids(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(item="food", with_detail=False)
    rest = insert(db, "restaurant", tour_id=t["tour_id"])
    menus = [
        insert(db, "restaurant_menu", restaurant_id=rest["restaurant_id"], name=f"菜{i}", price=50 + i, description=f"說明{i}")
        for i in range(3)
    ]
    mids = [str(m["restaurant_menu_id"]) for m in menus]
    _reverse_physical_order(db, "restaurant_menu", "restaurant_menu_id", mids)
    food = _detail(api, h, t["tour_id"])["food"]
    assert [m["restaurant_menu_id"] for m in food["menu"]] == sorted(mids)
    by_id = {str(m["restaurant_menu_id"]): m for m in menus}
    for m in food["menu"]:
        src = by_id[m["restaurant_menu_id"]]
        assert m == {
            "restaurant_menu_id": m["restaurant_menu_id"],
            "name": src["name"],
            "price": src["price"],
            "description": src["description"],
        }

    t2 = make_tour(item="hotel", with_detail=False)
    hotel = insert(db, "hotel", tour_id=t2["tour_id"])
    rooms = [insert(db, "hotel_room", hotel_id=hotel["hotel_id"], title=f"房{i}") for i in range(3)]
    rids = [str(r["hotel_room_id"]) for r in rooms]
    _reverse_physical_order(db, "hotel_room", "hotel_room_id", rids)
    got = _detail(api, h, t2["tour_id"])["hotel"]["rooms"]
    assert [r["hotel_room_id"] for r in got] == sorted(rids)
    assert set(got[0]) == {"hotel_room_id", "title", "capacity", "room_count", "image", "image_desc"}


def test_detail_menu_and_rooms_primary_sort_is_created_at(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(item="food", with_detail=False)
    rest = insert(db, "restaurant", tour_id=t["tour_id"])
    menus = [insert(db, "restaurant_menu", restaurant_id=rest["restaurant_id"], name=f"菜{i}") for i in range(3)]
    mids = sorted(str(m["restaurant_menu_id"]) for m in menus)
    # id 越小 created_at 越晚：依 created_at 排序的結果與 id 遞增順序相反
    for n, i in enumerate(mids):
        db.execute(
            "UPDATE restaurant_menu SET created_at = %s WHERE restaurant_menu_id = %s", (f"2026-01-0{3 - n} 00:00:00+00", i)
        )
    assert [m["restaurant_menu_id"] for m in _detail(api, h, t["tour_id"])["food"]["menu"]] == list(reversed(mids))

    t2 = make_tour(item="hotel", with_detail=False)
    hotel = insert(db, "hotel", tour_id=t2["tour_id"])
    rooms = [insert(db, "hotel_room", hotel_id=hotel["hotel_id"], title=f"房{i}") for i in range(3)]
    rids = sorted(str(r["hotel_room_id"]) for r in rooms)
    for n, i in enumerate(rids):
        db.execute("UPDATE hotel_room SET created_at = %s WHERE hotel_room_id = %s", (f"2026-01-0{3 - n} 00:00:00+00", i))
    got = _detail(api, h, t2["tour_id"])["hotel"]["rooms"]
    assert [r["hotel_room_id"] for r in got] == list(reversed(rids))


def test_detail_without_menu_has_empty_menu(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(item="food", with_detail=False)
    insert(db, "restaurant", tour_id=t["tour_id"])
    assert _detail(api, h, t["tour_id"])["food"]["menu"] == []


def test_detail_business_hours_ordered(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(item="food", with_detail=False)
    rest = insert(db, "restaurant", tour_id=t["tour_id"])
    for hours in ("17:00~21:00", "11:00~14:00"):  # 先寫晚的，排序後早的在前
        insert(db, "restaurant_business", restaurant_id=rest["restaurant_id"], week="週一", business_hours=hours)
    assert _detail(api, h, t["tour_id"])["food"]["open_times"]["週一"] == ["11:00~14:00", "17:00~21:00"]
