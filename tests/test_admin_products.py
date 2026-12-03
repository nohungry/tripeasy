"""P6a Task 14：後台商品列表（總數、排序、日期、LIKE 跳脫）、上下架（訊息、交易、鎖）、詳情（菜單、房型編號）。"""
import datetime
import json
import re
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote

import psycopg
import pytest
import requests

from conftest import API_BASE, ROOT, _db_params, auth_header, delete_tour, remove_uploaded_file, reversed_physical_order, uploaded_files, wait_until_blocked_by, TEST_TOUR_PREFIX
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


def _patch_status(api, headers, ids, status):
    return api.patch(STATUS, headers=headers, json={"tour_ids": ids, "tour_status": status}, timeout=20)


# ------------------------------------------------------------------ 列表


def test_list_has_total_and_stable_order(api, db, make_user, make_tour):
    h = _admin(make_user)
    tag = _tag()
    # 讓實體順序與 tour_id 排序相反且 created_at 全部相同；沒有主鍵 tie-break 時，同值列會依實體順序輸出
    tours = reversed_physical_order(
        db, "tour", "tour_id", lambda: _tours(make_tour, tag, 3),
        ids_of=lambda ts: [t["tour_id"] for t in ts], discard=lambda ts: [delete_tour(db, t["tour_id"]) for t in ts],
    )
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
    """依 tour_id 遞增順序上鎖：請求卡在較大的 tour 時，較小的 tour 已被鎖住（拿掉 ORDER BY tour_id 必紅）。

    鑑別力依賴 Seq Scan 計畫：沒有 ORDER BY 時要靠 Seq Scan 依實體位置（ctid）先掃到較大的 tour 才會卡住；
    若計畫改走 index scan（依 tour_id 順序），拿掉 ORDER BY 也不會紅。
    """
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
    menus = reversed_physical_order(
        db, "restaurant_menu", "restaurant_menu_id",
        lambda: [
            insert(db, "restaurant_menu", restaurant_id=rest["restaurant_id"], name=f"菜{i}", price=50 + i, description=f"說明{i}")
            for i in range(3)
        ],
        ids_of=lambda ms: [str(m["restaurant_menu_id"]) for m in ms],
        discard=lambda ms: [db.execute("DELETE FROM restaurant_menu WHERE restaurant_menu_id = %s", (m["restaurant_menu_id"],)) for m in ms],
    )
    mids = [str(m["restaurant_menu_id"]) for m in menus]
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
    rooms = reversed_physical_order(
        db, "hotel_room", "hotel_room_id",
        lambda: [insert(db, "hotel_room", hotel_id=hotel["hotel_id"], title=f"房{i}") for i in range(3)],
        ids_of=lambda rs: [str(r["hotel_room_id"]) for r in rs],
        discard=lambda rs: [db.execute("DELETE FROM hotel_room WHERE hotel_room_id = %s", (r["hotel_room_id"],)) for r in rs],
    )
    rids = [str(r["hotel_room_id"]) for r in rooms]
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


# ------------------------------------------------------------------ 編輯（P6a Task 15）

PATCHED = "更新成功"
HOURS_MSG_WORDS = ("營業時間", "星期")


def _patch(api, headers, tour_id, body):
    return api.patch(f"{ADMIN}/{tour_id}", headers=headers, json=body, timeout=20)


def _to_body(d):
    """詳情 GET 的 dbdata → PATCH／POST 欄位（task-15-brief 的對照表；status 不送）。"""
    tp = d["tour_product"]
    body = {
        "product_type": tp["type"], "product_item": tp["item"],
        "product_name": tp["title"], "product_slogan": tp["slogan"],
        "product_description": tp["description"], "product_notice": tp["notice"],
        "product_price": tp["price"], "product_days": tp["days"],
        "product_start_date": tp["tour_start_date"], "product_end_date": tp["tour_end_date"],
        "product_country": tp["country"], "product_region": tp["region"], "product_address": tp["address"],
        "product_google_map_url": tp["google_map_url"], "product_calendar_url": tp["calendar_url"],
        "product_preference1": tp["preference1"], "product_preference2": tp["preference2"],
        "product_preference3": tp["preference3"], "product_cover_image": tp["cover_image"],
    }
    for i in range(1, 7):
        body[f"product_img{i}"] = tp[f"img{i}"]
        body[f"product_img{i}_desc"] = tp[f"img{i}_desc"]
    if d.get("travel"):
        f = d["travel"]["features"]
        body["product_detail"] = {"itinerary": d["travel"]["itinerary"]}
        for i in range(3):
            body["product_detail"][f"feature_img{i + 1}"] = f[i]["img_url"]
            body["product_detail"][f"feature_desc{i + 1}"] = f[i]["description"]
    if d.get("food"):
        fd = d["food"]
        body["product_restaurant"] = {
            "reservation_limit": fd["max_people_per_day"], "website_info": fd["description"],
            "website_url": fd["link_url"],
            "business_hours_list": [
                {"week": w, "business_hours": h} for w, hs in fd["open_times"].items() for h in hs
            ],
            "menu_items": [{"name": m["name"], "price": m["price"], "description": m["description"]} for m in fd["menu"]],
        }
    if d.get("hotel"):
        body["product_hotel"] = {**d["hotel"]["services"], "rooms": [dict(r) for r in d["hotel"]["rooms"]]}
    return body


def _body_of(api, headers, tour_id):
    return _to_body(_detail(api, headers, tour_id))


def _food_tour(db, make_tour, hours=(("Monday", "11:00~14:00"), ("Monday", "17:00~21:00")), menus=3):
    t = make_tour(item="food", with_detail=False)
    rest = insert(db, "restaurant", tour_id=t["tour_id"])
    for w, hrs in hours:
        insert(db, "restaurant_business", restaurant_id=rest["restaurant_id"], week=w, business_hours=hrs)
    for i in range(menus):
        insert(db, "restaurant_menu", restaurant_id=rest["restaurant_id"], name=f"舊菜{i}", price=50 + i, description=f"說明{i}")
    return t, rest


def _hotel_tour(db, make_tour, n=2):
    t = make_tour(item="hotel", with_detail=False)
    hotel = insert(db, "hotel", tour_id=t["tour_id"], facility_desc="設施", food_desc="餐飲", room_desc="客房",
                   leisure_desc="休閒", traffic_desc="交通", other_desc="其他")
    tag = _tag()
    rooms = [insert(db, "hotel_room", hotel_id=hotel["hotel_id"], title=f"房{i}-{tag}", capacity=2 + i, room_count=5 + i)
             for i in range(n)]
    return t, hotel, rooms


def _tour_row(db, tour_id):
    return db.execute("SELECT title, status, price, updated_at FROM tour WHERE tour_id = %s", (tour_id,)).fetchone()


def _room_rows(db, hotel_id):
    return db.execute(
        "SELECT hotel_room_id::text, title, capacity, room_count, image, image_desc FROM hotel_room "
        "WHERE hotel_id = %s ORDER BY hotel_room_id", (hotel_id,)
    ).fetchall()


def _hours_rows(db, restaurant_id):
    return sorted(db.execute(
        "SELECT week, business_hours FROM restaurant_business WHERE restaurant_id = %s", (restaurant_id,)
    ).fetchall())


def _assert_no_open_tx(tour_id=None, hotel_id=None):
    """錯誤路徑回應之後立刻呼叫（先於任何其他 API 請求，避免後面的請求重用同一條 pool 連線而結束洩漏的交易）：
    用新連線對 tour（有房型時連房型）FOR UPDATE NOWAIT，必須成功；再斷言沒有 idle in transaction 的 backend。
    controller 的 finish 若沒有 ROLLBACK，連線帶著未結束的交易回到 pool，鎖還在，NOWAIT 會丟 LockNotAvailable。
    查無此行程的 404 沒有任何列鎖可以探測，只能靠 pg_stat_activity。"""
    probe = psycopg.connect(**_db_params())
    try:
        if tour_id is not None:
            probe.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE NOWAIT", (tour_id,))
        if hotel_id is not None:
            probe.execute("SELECT 1 FROM hotel_room WHERE hotel_id = %s FOR UPDATE NOWAIT", (hotel_id,))
        idle = probe.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND state = 'idle in transaction' AND pid <> pg_backend_pid()"
        ).fetchone()[0]
        assert idle == 0, f"有 {idle} 條連線停在 idle in transaction（錯誤路徑沒有 ROLLBACK）"
    finally:
        probe.rollback()
        probe.close()


@pytest.mark.parametrize("status", [1, 2])
def test_patch_keeps_status(api, db, make_user, make_tour, status):
    h = _admin(make_user)
    t = make_tour(status=status)
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    assert r.json()["message"] == PATCHED
    assert _status_of(db, t["tour_id"]) == status
    assert _tour_row(db, t["tour_id"])[0] == body["product_name"]


def test_patch_rejects_status_field(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(status=1)
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    body["product_status"] = 2
    before = _tour_row(db, t["tour_id"])
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    assert '"' not in r.json()["message"] and "product_status" not in r.json()["message"]
    assert _tour_row(db, t["tour_id"]) == before


def test_patch_replaces_business_hours(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour)
    body = _body_of(api, h, t["tour_id"])
    body["product_restaurant"]["business_hours_list"] = [
        {"week": "Monday", "business_hours": "10:00~12:00"},
        {"week": "Tuesday", "business_hours": "17:00~21:00"},
    ]
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    assert _hours_rows(db, rest["restaurant_id"]) == [("Monday", "10:00~12:00"), ("Tuesday", "17:00~21:00")]


def test_patch_hours_accept_multi_slot_and_midnight(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour)
    body = _body_of(api, h, t["tour_id"])
    body["product_restaurant"]["business_hours_list"] = [
        {"week": "Friday", "business_hours": "11:00~14:00, 17:00~21:00"},
        {"week": "Saturday", "business_hours": "17:00~00:00"},
    ]
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    assert _hours_rows(db, rest["restaurant_id"]) == [("Friday", "11:00~14:00, 17:00~21:00"), ("Saturday", "17:00~00:00")]


@pytest.mark.parametrize("hours", [
    "9:00~12:00", "09:00-12:00", "09:00~12:00,17:00~21:00", "09:00~12:00; 17:00~21:00", "09:00~24:00",
    "09:00~12:60", "09:00~12:00, ", "", "公休", "09:00~12:00 ",
])
def test_patch_rejects_bad_business_hours(api, db, make_user, make_tour, hours):
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour)
    body = _body_of(api, h, t["tour_id"])
    before = (_tour_row(db, t["tour_id"]), _hours_rows(db, rest["restaurant_id"]))
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    body["product_restaurant"]["business_hours_list"] = [{"week": "Monday", "business_hours": hours}]
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    msg = r.json()["message"]
    assert "營業時間" in msg and '"' not in msg and "business_hours" not in msg, msg
    assert (_tour_row(db, t["tour_id"]), _hours_rows(db, rest["restaurant_id"])) == before


@pytest.mark.parametrize("week", ["Mon", "monday", "週一", "", "Sun"])
def test_patch_rejects_bad_week(api, db, make_user, make_tour, week):
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour)
    body = _body_of(api, h, t["tour_id"])
    before = (_tour_row(db, t["tour_id"]), _hours_rows(db, rest["restaurant_id"]))
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    body["product_restaurant"]["business_hours_list"] = [{"week": week, "business_hours": "09:00~12:00"}]
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    msg = r.json()["message"]
    assert "星期" in msg and '"' not in msg and "week" not in msg, msg
    assert (_tour_row(db, t["tour_id"]), _hours_rows(db, rest["restaurant_id"])) == before


def test_patch_hours_order_in_get_follows_time_not_request(api, db, make_user, make_tour):
    """同一天兩列、送入順序與時間順序相反：GET 依 week, business_hours 排序，結果是時間順序。"""
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour)
    body = _body_of(api, h, t["tour_id"])
    body["product_restaurant"]["business_hours_list"] = [
        {"week": "Monday", "business_hours": "17:00~21:00"},
        {"week": "Monday", "business_hours": "09:00~12:00"},
    ]
    assert _patch(api, h, t["tour_id"], body).status_code == 200
    assert _detail(api, h, t["tour_id"])["food"]["open_times"]["Monday"] == ["09:00~12:00", "17:00~21:00"]


def test_patch_replaces_menu(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour, menus=3)
    body = _body_of(api, h, t["tour_id"])
    body["product_restaurant"]["menu_items"] = [
        {"name": "新菜甲", "price": 120, "description": "甲"},
        {"name": "新菜乙", "price": 80, "description": None},
    ]
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    rows = db.execute(
        "SELECT name, price, description FROM restaurant_menu WHERE restaurant_id = %s ORDER BY created_at, restaurant_menu_id",
        (rest["restaurant_id"],),
    ).fetchall()
    assert rows == [("新菜甲", 120.0, "甲"), ("新菜乙", 80.0, None)]


def test_patch_menu_order_follows_request(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour, menus=1)
    names = ["丙", "乙", "甲"]
    for _ in range(5):
        body = _body_of(api, h, t["tour_id"])
        body["product_restaurant"]["menu_items"] = [{"name": n, "price": 10, "description": ""} for n in names]
        assert _patch(api, h, t["tour_id"], body).status_code == 200
        assert [m["name"] for m in _detail(api, h, t["tour_id"])["food"]["menu"]] == names


def test_patch_inserted_rows_have_strictly_increasing_created_at(api, db, make_user, make_tour):
    """新插入的菜單、營業時間、房型各自在同一交易內，created_at 必須依送入順序嚴格遞增（clock_timestamp，不是 now()）。"""
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour)
    names = ["菜丙", "菜乙", "菜甲", "菜丁"]
    slots = [("Monday", "17:00~21:00"), ("Monday", "09:00~12:00"), ("Tuesday", "10:00~11:00"), ("Sunday", "10:00~11:00")]
    body = _body_of(api, h, t["tour_id"])
    body["product_restaurant"]["menu_items"] = [{"name": n, "price": 1, "description": ""} for n in names]
    body["product_restaurant"]["business_hours_list"] = [{"week": w, "business_hours": x} for w, x in slots]
    assert _patch(api, h, t["tour_id"], body).status_code == 200
    created = dict(db.execute("SELECT name, created_at FROM restaurant_menu WHERE restaurant_id = %s", (rest["restaurant_id"],)).fetchall())
    seq = [created[n] for n in names]
    assert all(a < b for a, b in zip(seq, seq[1:])), seq
    created = {(w, x): c for w, x, c in db.execute(
        "SELECT week, business_hours, created_at FROM restaurant_business WHERE restaurant_id = %s", (rest["restaurant_id"],))}
    seq = [created[s] for s in slots]
    assert all(a < b for a, b in zip(seq, seq[1:])), seq

    t2, hotel, rooms = _hotel_tour(db, make_tour, n=1)
    body = _body_of(api, h, t2["tour_id"])
    titles = [f"新房丙-{_tag()}", f"新房乙-{_tag()}", f"新房甲-{_tag()}"]
    for ti in titles:
        body["product_hotel"]["rooms"].append({"title": ti, "capacity": 2, "room_count": 1, "image": "https://img.example.com/n.jpg", "image_desc": "新"})
    assert _patch(api, h, t2["tour_id"], body).status_code == 200
    created = dict(db.execute("SELECT title, created_at FROM hotel_room WHERE hotel_id = %s", (hotel["hotel_id"],)).fetchall())
    seq = [created[ti] for ti in titles]
    assert all(a < b for a, b in zip(seq, seq[1:])), seq


def test_patch_updates_only_target_room(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=2)
    other_before = [r for r in _room_rows(db, hotel["hotel_id"]) if r[0] == str(rooms[1]["hotel_room_id"])]
    body = _body_of(api, h, t["tour_id"])
    target = next(r for r in body["product_hotel"]["rooms"] if r["hotel_room_id"] == str(rooms[0]["hotel_room_id"]))
    target.update(capacity=4, room_count=9, image="https://img.example.com/changed.jpg", image_desc="改過")
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    after = {x[0]: x for x in _room_rows(db, hotel["hotel_id"])}
    assert after[str(rooms[0]["hotel_room_id"])][2:] == (4, 9, "https://img.example.com/changed.jpg", "改過")
    assert [after[str(rooms[1]["hotel_room_id"])]] == other_before
    assert len(after) == 2


def test_patch_room_capacity_and_count_not_swapped(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=1)
    body = _body_of(api, h, t["tour_id"])
    body["product_hotel"]["rooms"][0].update(capacity=2, room_count=5)
    assert _patch(api, h, t["tour_id"], body).status_code == 200
    row = db.execute("SELECT capacity, room_count FROM hotel_room WHERE hotel_room_id = %s", (rooms[0]["hotel_room_id"],)).fetchone()
    assert row == (2, 5)
    body["product_hotel"]["rooms"][0].update(capacity=3, room_count=7)
    assert _patch(api, h, t["tour_id"], body).status_code == 200
    row = db.execute("SELECT capacity, room_count FROM hotel_room WHERE hotel_room_id = %s", (rooms[0]["hotel_room_id"],)).fetchone()
    assert row == (3, 7)


def test_patch_adds_room_without_id(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=1)
    body = _body_of(api, h, t["tour_id"])
    body["product_hotel"]["rooms"].append(
        {"title": "新房型", "capacity": 3, "room_count": 2, "image": "https://img.example.com/n.jpg", "image_desc": "新"})
    assert _patch(api, h, t["tour_id"], body).status_code == 200
    got = _detail(api, h, t["tour_id"])["hotel"]["rooms"]
    assert [r["title"] for r in got][0] == rooms[0]["title"] and got[1]["title"] == "新房型"
    assert (got[1]["capacity"], got[1]["room_count"]) == (3, 2) and got[1]["hotel_room_id"]


def test_patch_new_room_any_title_ok(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=1)
    body = _body_of(api, h, t["tour_id"])
    title = f"任意名稱-{_tag()}"
    body["product_hotel"]["rooms"].append(
        {"title": title, "capacity": 1, "room_count": 1, "image": "https://img.example.com/n.jpg", "image_desc": "新"})
    assert _patch(api, h, t["tour_id"], body).status_code == 200
    assert db.execute("SELECT count(*) FROM hotel_room WHERE hotel_id = %s AND title = %s", (hotel["hotel_id"], title)).fetchone()[0] == 1


def test_patch_room_of_other_hotel_is_404_and_rolls_back(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=2)
    t2, hotel2, rooms2 = _hotel_tour(db, make_tour, n=1)
    before = (_tour_row(db, t["tour_id"]), _room_rows(db, hotel["hotel_id"]), _room_rows(db, hotel2["hotel_id"]))
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    body["product_hotel"]["facility_desc"] = "被改過的設施"
    body["product_hotel"]["rooms"][0].update(capacity=9, room_count=9)  # 第一筆是自己的，之後的才會失敗
    body["product_hotel"]["rooms"].append({
        "hotel_room_id": str(rooms2[0]["hotel_room_id"]), "title": rooms2[0]["title"], "capacity": 7, "room_count": 7,
        "image": "https://img.example.com/x.jpg", "image_desc": "x"})
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "查無此房型"
    _assert_no_open_tx(t["tour_id"], hotel["hotel_id"])
    after = (_tour_row(db, t["tour_id"]), _room_rows(db, hotel["hotel_id"]), _room_rows(db, hotel2["hotel_id"]))
    assert after == before
    assert db.execute("SELECT facility_desc FROM hotel WHERE hotel_id = %s", (hotel["hotel_id"],)).fetchone()[0] == "設施"


def test_patch_room_count_zero_allowed(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=1)
    body = _body_of(api, h, t["tour_id"])
    body["product_hotel"]["rooms"][0]["room_count"] = 0
    assert _patch(api, h, t["tour_id"], body).status_code == 200
    assert db.execute("SELECT room_count FROM hotel_room WHERE hotel_room_id = %s", (rooms[0]["hotel_room_id"],)).fetchone()[0] == 0


def test_patch_existing_room_title_change_is_400(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=2)
    before = (_tour_row(db, t["tour_id"]), _room_rows(db, hotel["hotel_id"]))
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    body["product_hotel"]["rooms"][0].update(capacity=9)
    body["product_hotel"]["rooms"][1]["title"] = "改名了"
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "既有房型的名稱不可修改"
    _assert_no_open_tx(t["tour_id"], hotel["hotel_id"])
    assert (_tour_row(db, t["tour_id"]), _room_rows(db, hotel["hotel_id"])) == before


def test_room_count_zero_means_no_vacancy(api, db, make_user, make_tour):
    h = _admin(make_user)
    guest = make_user()
    t, hotel, rooms = _hotel_tour(db, make_tour, n=1)
    title = rooms[0]["title"]
    body = _body_of(api, h, t["tour_id"])
    body["product_hotel"]["rooms"][0]["room_count"] = 0
    assert _patch(api, h, t["tour_id"], body).status_code == 200
    row = db.execute(
        "SELECT booking_count, room_count FROM hotel_booking(%s, now()::timestamp + interval '1 day', now()::timestamp + interval '2 days', %s)",
        (title, t["tour_id"]),
    ).fetchone()
    assert row == (0, 0)
    start = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    end = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()
    r = api.post(
        f"/api/v1/user/trade/cart/{t['tour_id']}", headers=auth_header(guest), timeout=10,
        json={"type": "backpacker", "item": "hotel", "people": 1, "options": {"start_date": start, "end_date": end, "room_type": title}},
    )
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "選擇的房間已無空房"


@pytest.mark.parametrize("make_body", ["none", "empty", "array"])
def test_patch_missing_body_is_400(api, db, make_user, make_tour, make_body):
    h = _admin(make_user)
    t = make_tour()
    before = _tour_row(db, t["tour_id"])
    url = f"{ADMIN}/{t['tour_id']}"
    if make_body == "none":
        r = api.patch(url, headers=h, timeout=20)
    elif make_body == "empty":
        r = api.patch(url, headers=h, json={}, timeout=20)
    else:
        r = api.patch(url, headers=h, json=[], timeout=20)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "欄位未填寫正確"
    assert _tour_row(db, t["tour_id"]) == before


def test_patch_non_uuid_tour_id_is_400(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour()
    body = _body_of(api, h, t["tour_id"])
    r = _patch(api, h, "not-a-uuid", body)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "ID 格式不正確，需為 UUID 格式"


def test_patch_unknown_tour_is_404(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour()
    body = _body_of(api, h, t["tour_id"])
    r = _patch(api, h, str(uuid.uuid4()), body)
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "查無此項目"
    _assert_no_open_tx()


def test_patch_change_item_or_type_is_400(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(item="travel")
    before = _tour_row(db, t["tour_id"])
    for field, value in (("product_item", "spot"), ("product_type", "backpacker")):
        body = _body_of(api, h, t["tour_id"])
        body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
        body[field] = value
        r = _patch(api, h, t["tour_id"], body)
        assert r.status_code == 400, (field, r.text)
        assert r.json()["message"] == "「大分類」與「小分類」不可修改"
        _assert_no_open_tx(t["tour_id"])
        assert _tour_row(db, t["tour_id"]) == before


def test_patch_wrong_sub_object_is_400(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour)
    before = _tour_row(db, t["tour_id"])
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    body["product_hotel"] = {"facility_desc": "x", "rooms": []}
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "「小分類」與填寫的內容不符"
    _assert_no_open_tx(t["tour_id"])
    assert _tour_row(db, t["tour_id"]) == before

    t2 = make_tour(item="travel")
    before2 = _tour_row(db, t2["tour_id"])
    body = _body_of(api, h, t2["tour_id"])
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    body["product_restaurant"] = _body_of(api, h, t["tour_id"])["product_restaurant"]
    r = _patch(api, h, t2["tour_id"], body)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "「小分類」與填寫的內容不符"
    _assert_no_open_tx(t2["tour_id"])
    assert _tour_row(db, t2["tour_id"]) == before2


def test_patch_missing_sub_row_is_404_and_rolls_back(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(item="food", with_detail=False)  # 沒有 restaurant 列
    before = _tour_row(db, t["tour_id"])
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    body["product_restaurant"] = {
        "reservation_limit": 1, "website_info": "x", "website_url": "https://r.example.com",
        "business_hours_list": [], "menu_items": []}
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "查無此項目"
    _assert_no_open_tx(t["tour_id"])
    assert _tour_row(db, t["tour_id"]) == before


@pytest.mark.parametrize("item", ["travel", "spot", "hotel"])
def test_patch_missing_sub_row_is_404_and_rolls_back_other_items(api, db, make_user, make_tour, item):
    """travel／spot 沒有 tour_detail 列、hotel 沒有 hotel 列：404，tour 欄位不變，連線沒有洩漏交易。"""
    h = _admin(make_user)
    t = make_tour(item=item, with_detail=False)
    before = _tour_row(db, t["tour_id"])
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    if item == "hotel":
        body["product_hotel"] = {"facility_desc": "x", "rooms": []}
    else:
        body["product_detail"] = {
            **{f"feature_img{i}": f"https://img.example.com/f{i}.jpg" for i in (1, 2, 3)},
            **{f"feature_desc{i}": f"特色{i}" for i in (1, 2, 3)}, "itinerary": "行程"}
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 404, r.text
    assert r.json()["message"] == "查無此項目"
    _assert_no_open_tx(t["tour_id"])
    assert _tour_row(db, t["tour_id"]) == before


def _strip_volatile(d):
    d = json.loads(json.dumps(d))
    d["tour_product"].pop("updated_at", None)
    if d.get("food"):
        d["food"]["menu"] = [{k: m[k] for k in ("name", "price", "description")} for m in d["food"]["menu"]]
    return d


@pytest.mark.parametrize("item", ["travel", "spot", "food", "hotel"])
def test_patch_round_trip_from_detail(api, db, make_user, make_tour, item):
    h = _admin(make_user)
    if item == "food":
        t, _ = _food_tour(db, make_tour, hours=(("Monday", "11:00~14:00"), ("Monday", "17:00~21:00"), ("Friday", "17:00~00:00")))
    elif item == "hotel":
        t, _, _ = _hotel_tour(db, make_tour)
    else:
        t = make_tour(item=item)
    first = _detail(api, h, t["tour_id"])
    r = _patch(api, h, t["tour_id"], _to_body(first))
    assert r.status_code == 200, r.text
    assert _strip_volatile(_detail(api, h, t["tour_id"])) == _strip_volatile(first)


def test_patch_round_trip_from_detail_with_dates(api, db, make_user, make_tour):
    """對照表的日期列（tour_start_date／tour_end_date → product_start_date／product_end_date，含 end > start 規則）也要原封存回。"""
    h = _admin(make_user)
    t = make_tour(item="travel", start_date=datetime.date(2030, 3, 1), end_date=datetime.date(2030, 3, 5))
    first = _detail(api, h, t["tour_id"])
    assert first["tour_product"]["tour_start_date"] and first["tour_product"]["tour_end_date"]
    r = _patch(api, h, t["tour_id"], _to_body(first))
    assert r.status_code == 200, r.text
    assert _strip_volatile(_detail(api, h, t["tour_id"])) == _strip_volatile(first)


def test_patch_round_trip_from_seed_food_tour_copy(api, db, make_user):
    """seed 的 food 行程（完整英文 week、逗號多段、跨午夜）GET 後原封不動 PATCH 要成功。
    GC9：不寫 seed，把一個 seed food 行程的 tour／restaurant／營業時間／菜單複製成測試行程再編輯。"""
    h = _admin(make_user)
    src = db.execute(
        "SELECT t.tour_id FROM tour t JOIN restaurant r ON r.tour_id = t.tour_id "
        "WHERE t.item = 'food' AND NOT starts_with(t.title, %s) "
        "AND EXISTS (SELECT 1 FROM restaurant_business b WHERE b.restaurant_id = r.restaurant_id AND b.business_hours LIKE '%%, %%') "
        "ORDER BY t.tour_id LIMIT 1", (TEST_TOUR_PREFIX,),
    ).fetchone()
    assert src, "seed 沒有逗號多段營業時間的 food 行程"
    new_id = None
    try:
        cols = [c for (c,) in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'tour' AND column_name <> 'tour_id' ORDER BY ordinal_position")]
        title = f"{TEST_TOUR_PREFIX}{_tag()}-seed-copy"
        select_cols = ", ".join("%s" if c == "title" else c for c in cols)
        new_id = str(db.execute(
            f"INSERT INTO tour ({', '.join(cols)}) SELECT {select_cols} FROM tour WHERE tour_id = %s RETURNING tour_id",
            (title, src[0])).fetchone()[0])
        new_rest = db.execute(
            "INSERT INTO restaurant (tour_id, reservation_limit, website_info, website_url) "
            "SELECT %s, reservation_limit, website_info, website_url FROM restaurant WHERE tour_id = %s RETURNING restaurant_id",
            (new_id, src[0])).fetchone()[0]
        old_rest = db.execute("SELECT restaurant_id FROM restaurant WHERE tour_id = %s", (src[0],)).fetchone()[0]
        db.execute(
            "INSERT INTO restaurant_business (restaurant_id, week, business_hours) "
            "SELECT %s, week, business_hours FROM restaurant_business WHERE restaurant_id = %s", (new_rest, old_rest))
        db.execute(
            "INSERT INTO restaurant_menu (restaurant_id, name, price, description) "
            "SELECT %s, name, price, description FROM restaurant_menu WHERE restaurant_id = %s", (new_rest, old_rest))
        first = _detail(api, h, new_id)
        assert any(", " in v for vs in first["food"]["open_times"].values() for v in vs)
        r = _patch(api, h, new_id, _to_body(first))
        assert r.status_code == 200, r.text
        assert _hours_rows(db, new_rest) == sorted(
            (w, v) for w, vs in first["food"]["open_times"].items() for v in vs)
        assert _strip_volatile(_detail(api, h, new_id)) == _strip_volatile(first)
    finally:
        if new_id:
            delete_tour(db, new_id)


# ---- Fix round 1：子物件必填規則、天數、房型同名、價格與長度

def _sub_snapshot(db, tour_id):
    sqls = {
        "detail": "SELECT feature_img1, feature_desc1, feature_img2, feature_desc2, feature_img3, feature_desc3, itinerary "
                  "FROM tour_detail WHERE tour_id = %s",
        "restaurant": "SELECT reservation_limit, website_info, website_url FROM restaurant WHERE tour_id = %s",
        "hours": "SELECT b.week, b.business_hours FROM restaurant_business b JOIN restaurant r USING (restaurant_id) "
                 "WHERE r.tour_id = %s ORDER BY 1, 2",
        "menu": "SELECT m.restaurant_menu_id::text, m.name, m.price, m.description FROM restaurant_menu m "
                "JOIN restaurant r USING (restaurant_id) WHERE r.tour_id = %s ORDER BY 1",
        "hotel": "SELECT facility_desc, food_desc, room_desc, leisure_desc, traffic_desc, other_desc FROM hotel WHERE tour_id = %s",
        "rooms": "SELECT r.hotel_room_id::text, r.title, r.capacity, r.room_count, r.image, r.image_desc FROM hotel_room r "
                 "JOIN hotel h USING (hotel_id) WHERE h.tour_id = %s ORDER BY 1",
    }
    return {k: db.execute(q, (tour_id,)).fetchall() for k, q in sqls.items()}


def _make_item_tour(db, make_tour, item):
    if item == "food":
        return _food_tour(db, make_tour)[0]
    if item == "hotel":
        return _hotel_tour(db, make_tour)[0]
    return make_tour(item=item)


def _edited_name():
    return f"{TEST_TOUR_PREFIX}{_tag()}-edited"


@pytest.mark.parametrize("missing", ["business_hours_list", "menu_items"])
def test_patch_food_requires_hours_and_menu_lists(api, db, make_user, make_tour, missing):
    """(B) 營業時間與菜單是整份取代：沒帶不代表保留，回 400，tour 與子表完全不變。"""
    h = _admin(make_user)
    t, rest = _food_tour(db, make_tour)
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = _edited_name()
    del body["product_restaurant"][missing]
    before = (_tour_row(db, t["tour_id"]), _sub_snapshot(db, t["tour_id"]))
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    msg = r.json()["message"]
    assert '"' not in msg and "business_hours_list" not in msg and "menu_items" not in msg, msg
    assert (_tour_row(db, t["tour_id"]), _sub_snapshot(db, t["tour_id"])) == before


@pytest.mark.parametrize("item", ["travel", "spot", "food", "hotel"])
def test_patch_without_sub_object_keeps_sub_tables(api, db, make_user, make_tour, item):
    """(C) 對應的子物件整個沒帶：200，只更新 tour，子表內容（含菜單與房型編號）完全不變。"""
    h = _admin(make_user)
    t = _make_item_tour(db, make_tour, item)
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = _edited_name()
    for key in ("product_detail", "product_restaurant", "product_hotel"):
        body.pop(key, None)
    before = _sub_snapshot(db, t["tour_id"])
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    assert _tour_row(db, t["tour_id"])[0] == body["product_name"]
    assert _sub_snapshot(db, t["tour_id"]) == before


def test_patch_hotel_without_rooms_keeps_rooms(api, db, make_user, make_tour):
    """rooms 選填：沒帶時房型不變（不刪除、不更新），飯店說明照更新。"""
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=2)
    body = _body_of(api, h, t["tour_id"])
    body["product_hotel"].pop("rooms")
    body["product_hotel"]["facility_desc"] = "只改設施說明"
    before = _room_rows(db, hotel["hotel_id"])
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    assert _room_rows(db, hotel["hotel_id"]) == before
    assert db.execute("SELECT facility_desc FROM hotel WHERE hotel_id = %s", (hotel["hotel_id"],)).fetchone()[0] == "只改設施說明"


def test_patch_travel_days_zero_is_400(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(item="travel")
    before = _tour_row(db, t["tour_id"])
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = _edited_name()
    body["product_days"] = 0
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    msg = r.json()["message"]
    assert "天數" in msg and '"' not in msg and "product_days" not in msg, msg
    assert _tour_row(db, t["tour_id"]) == before


@pytest.mark.parametrize("item", ["hotel", "food", "spot"])
def test_patch_non_travel_days_zero_is_200(api, db, make_user, make_tour, item):
    h = _admin(make_user)
    t = _make_item_tour(db, make_tour, item)
    body = _body_of(api, h, t["tour_id"])
    body["product_days"] = 0
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    assert db.execute("SELECT days FROM tour WHERE tour_id = %s", (t["tour_id"],)).fetchone()[0] == 0


DUP_ROOM = "房型名稱不可重複"


def _new_room(title):
    return {"title": title, "capacity": 2, "room_count": 1, "image": "https://img.example.com/n.jpg", "image_desc": "新"}


def test_patch_new_room_same_title_as_existing_is_400(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=2)
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = _edited_name()
    body["product_hotel"]["facility_desc"] = "被改過的設施"
    body["product_hotel"]["rooms"][0].update(capacity=9, room_count=9)
    body["product_hotel"]["rooms"].append(_new_room(rooms[1]["title"]))
    before = (_tour_row(db, t["tour_id"]), _sub_snapshot(db, t["tour_id"]))
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == DUP_ROOM
    _assert_no_open_tx(t["tour_id"], hotel["hotel_id"])
    assert (_tour_row(db, t["tour_id"]), _sub_snapshot(db, t["tour_id"])) == before


def test_patch_two_new_rooms_same_title_is_400(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=1)
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = _edited_name()
    same = f"同名新房-{_tag()}"
    body["product_hotel"]["rooms"] += [_new_room(same), _new_room(same)]
    before = (_tour_row(db, t["tour_id"]), _sub_snapshot(db, t["tour_id"]))
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == DUP_ROOM
    _assert_no_open_tx(t["tour_id"], hotel["hotel_id"])
    assert (_tour_row(db, t["tour_id"]), _sub_snapshot(db, t["tour_id"])) == before
    assert db.execute("SELECT count(*) FROM hotel_room WHERE hotel_id = %s AND title = %s", (hotel["hotel_id"], same)).fetchone()[0] == 0


LONG255 = "長" * 256
LONG100 = "長" * 101
LONG_URL = "https://x.example.com/" + "a" * 240  # 262 字元的合法網址


def _set_new_room(key, value):
    def mutate(b):
        room = _new_room(f"超長房-{_tag()}")
        room[key] = value
        b["product_hotel"]["rooms"].append(room)
    return mutate


def _set_new_room_title(b):
    b["product_hotel"]["rooms"].append(_new_room("房" * 101))  # cart_item／order_item.room_type 是 VARCHAR(100)


# (item, 修改函式)：每一項只違反一條規則；欄位與長度對照 migrations（V1__tripeasy_sql.sql）
VALIDATION_CASES = {
    "price_decimal": ("travel", lambda b: b.update(product_price=12.5), "必須是整數"),
    "country": ("travel", lambda b: b.update(product_country=LONG100), "超過長度上限"),
    "region": ("travel", lambda b: b.update(product_region=LONG100), "超過長度上限"),
    "google_map_url": ("travel", lambda b: b.update(product_google_map_url=LONG_URL), "超過長度上限"),
    "calendar_url": ("travel", lambda b: b.update(product_calendar_url=LONG_URL), "超過長度上限"),
    "name": ("travel", lambda b: b.update(product_name=LONG255), "超過長度上限"),
    "slogan": ("travel", lambda b: b.update(product_slogan=LONG255), "超過長度上限"),
    "img1_desc": ("travel", lambda b: b.update(product_img1_desc=LONG255), "超過長度上限"),
    "feature_desc1": ("travel", lambda b: b["product_detail"].update(feature_desc1=LONG255), "超過長度上限"),
    "website_url": ("food", lambda b: b["product_restaurant"].update(website_url=LONG_URL), "超過長度上限"),
    "menu_name": ("food", lambda b: b["product_restaurant"]["menu_items"][0].update(name=LONG255), "超過長度上限"),
    "room_title": ("hotel", _set_new_room_title, "超過長度上限"),
    "room_image_desc": ("hotel", _set_new_room("image_desc", LONG255), "超過長度上限"),
    "feature_desc2": ("travel", lambda b: b["product_detail"].update(feature_desc2=LONG255), "超過長度上限"),
    "feature_desc3": ("travel", lambda b: b["product_detail"].update(feature_desc3=LONG255), "超過長度上限"),
    **{f"img{i}_desc": ("travel", (lambda i: lambda b: b.update({f"product_img{i}_desc": LONG255}))(i), "超過長度上限")
       for i in range(2, 7)},
    "preference1_over_smallint": ("travel", lambda b: b.update(product_preference1=32768), "超過上限"),
    "preference1_below_min": ("travel", lambda b: b.update(product_preference1=0), "不可小於"),
    "preference2_below_min": ("travel", lambda b: b.update(product_preference2=-1), "不可小於"),
    "preference3_below_min": ("travel", lambda b: b.update(product_preference3=0), "不可小於"),
    "price_over_int": ("travel", lambda b: b.update(product_price=2147483648), "超過上限"),
    "days_over_int": ("travel", lambda b: b.update(product_days=2147483648), "超過上限"),
    "preference_over_smallint": ("travel", lambda b: b.update(product_preference2=32768), "超過上限"),
    "reservation_limit_over_int": ("food", lambda b: b["product_restaurant"].update(reservation_limit=2147483648), "超過上限"),
    "room_capacity_over_int": ("hotel", lambda b: b["product_hotel"]["rooms"][0].update(capacity=2147483648), "超過上限"),
    "room_count_over_int": ("hotel", lambda b: b["product_hotel"]["rooms"][0].update(room_count=2147483648), "超過上限"),
}


@pytest.mark.parametrize("case", list(VALIDATION_CASES))
def test_patch_rejects_non_integer_price_and_overlong_strings(api, db, make_user, make_tour, case):
    item, mutate, expect = VALIDATION_CASES[case]
    h = _admin(make_user)
    t = _make_item_tour(db, make_tour, item)
    body = _body_of(api, h, t["tour_id"])
    mutate(body)
    before = (_tour_row(db, t["tour_id"]), _sub_snapshot(db, t["tour_id"]))
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 400, r.text
    msg = r.json()["message"]
    assert expect in msg and '"' not in msg and "product_" not in msg and "_" not in msg, msg
    assert (_tour_row(db, t["tour_id"]), _sub_snapshot(db, t["tour_id"])) == before


def _post_fields(item="travel", **over):
    fields = {
        "product_name": f"{TEST_TOUR_PREFIX}{_tag()}-post", "product_price": "1000", "product_description": "描述",
        "product_type": "tourgroup" if item == "travel" else "backpacker", "product_item": item, "product_status": "1",
        "product_slogan": "標語", "product_days": "3", "product_country": "日本", "product_region": "東京",
        "product_address": "地址", "product_google_map_url": "https://maps.example.com/x",
        "product_calendar_url": "https://cal.example.com/x", "product_preference1": "1", "product_preference2": "2",
        "product_preference3": "3", **{f"product_img{i}_desc": f"圖{i}" for i in range(1, 7)},
    }
    if item == "travel":
        fields["product_detail"] = json.dumps({**{f"feature_desc{i}": f"特色{i}" for i in (1, 2, 3)}, "itinerary": "行程"})
    elif item == "food":
        fields["product_restaurant"] = json.dumps({
            "reservation_limit": 4, "website_info": "介紹", "website_url": "https://r.example.com",
            "business_hours_list": [{"week": "Monday", "business_hours": "11:00~14:00"}],
            "menu_items": [{"name": "菜", "price": 10, "description": ""}]})
    elif item == "hotel":
        fields["product_hotel"] = json.dumps({"facility_desc": "設施", "rooms": [
            {"title": "房", "capacity": 2, "room_count": 1, "image": "https://img.example.com/r.jpg", "image_desc": "說明"}]})
    fields.update(over)
    return fields


def _post(api, headers, fields):
    # 文字欄位用 multipart 送出，十個必填圖片欄位各帶一個極小的假 PNG（圖片欄位檢查在驗證之前）；
    # 驗證失敗在 controller（上傳到儲存、寫入 DB）之前就回 400，所以沒有任何東西被上傳
    images = ["product_cover_image", *[f"product_img{i}" for i in range(1, 7)], *[f"feature_img{i}" for i in range(1, 4)]]
    files = {k: (None, v) for k, v in fields.items()}
    files.update({k: (f"{k}.png", b"\x89PNG\r\n", "image/png") for k in images})
    return api.post(f"{ADMIN}/add", headers=headers, files=files, timeout=20)


POST_CASES = {
    "price_decimal": ("travel", {"product_price": "12.5"}, "「價格」必須是整數"),
    "country": ("travel", {"product_country": LONG100}, "「國家」超過長度上限"),
    "region": ("travel", {"product_region": LONG100}, "「地區」超過長度上限"),
    "google_map_url": ("travel", {"product_google_map_url": LONG_URL}, "「地圖連結」超過長度上限"),
    "calendar_url": ("travel", {"product_calendar_url": LONG_URL}, "「行事曆連結」超過長度上限"),
    "feature_desc1": ("travel", {"product_detail": json.dumps({
        "feature_desc1": LONG255, "feature_desc2": "二", "feature_desc3": "三", "itinerary": "行程"})}, "「特色說明一」超過長度上限"),
    "website_url": ("food", {"product_restaurant": json.dumps({
        "reservation_limit": 4, "website_info": "介紹", "website_url": LONG_URL,
        "business_hours_list": [], "menu_items": []})}, "「餐廳網址」超過長度上限"),
    "menu_name": ("food", {"product_restaurant": json.dumps({
        "reservation_limit": 4, "website_info": "介紹", "website_url": "https://r.example.com",
        "business_hours_list": [], "menu_items": [{"name": LONG255, "price": 10}]})}, "「菜名」超過長度上限"),
    "room_title": ("hotel", {"product_hotel": json.dumps({"rooms": [
        {"title": LONG100, "capacity": 2, "room_count": 1, "image": "https://img.example.com/r.jpg", "image_desc": "說明"}]})},
        "「房型名稱」超過長度上限"),
    "room_image_desc": ("hotel", {"product_hotel": json.dumps({"rooms": [
        {"title": "房", "capacity": 2, "room_count": 1, "image": "https://img.example.com/r.jpg", "image_desc": LONG255}]})},
        "「房型圖片說明」超過長度上限"),
    "preference1_below_min": ("travel", {"product_preference1": "0"}, "「偏好一」不可小於允許的最小值"),
    "preference2_below_min": ("travel", {"product_preference2": "-1"}, "「偏好二」不可小於允許的最小值"),
    "preference3_below_min": ("travel", {"product_preference3": "0"}, "「偏好三」不可小於允許的最小值"),
    "price_over_int": ("travel", {"product_price": "2147483648"}, "「價格」超過上限"),
    "days_over_int": ("travel", {"product_days": "2147483648"}, "「天數」超過上限"),
    "preference_over_smallint": ("travel", {"product_preference3": "32768"}, "「偏好三」超過上限"),
    "reservation_limit_over_int": ("food", {"product_restaurant": json.dumps({
        "reservation_limit": 2147483648, "website_info": "介紹", "website_url": "https://r.example.com",
        "business_hours_list": [], "menu_items": []})}, "「每日預約上限」超過上限"),
    "room_capacity_over_int": ("hotel", {"product_hotel": json.dumps({"rooms": [
        {"title": "房", "capacity": 2147483648, "room_count": 1, "image": "https://img.example.com/r.jpg", "image_desc": "說明"}]})},
        "「可住人數」超過上限"),
    "room_count_over_int": ("hotel", {"product_hotel": json.dumps({"rooms": [
        {"title": "房", "capacity": 2, "room_count": 2147483648, "image": "https://img.example.com/r.jpg", "image_desc": "說明"}]})},
        "「房間數」超過上限"),
    "business_hours_unpadded": ("food", {"product_restaurant": json.dumps({
        "reservation_limit": 4, "website_info": "介紹", "website_url": "https://r.example.com",
        "business_hours_list": [{"week": "Monday", "business_hours": "9:00~12:00"}], "menu_items": []})},
        "「營業時間」格式需為補零的 HH:MM~HH:MM，多段請以逗號加空白串接，例如 11:00~14:00, 17:00~21:00"),
}


@pytest.mark.parametrize("case", list(POST_CASES))
def test_post_add_rejects_with_same_rules(api, db, make_user, case):
    """新增與編輯共用同一份規則（價格整數、長度上限、營業時間補零）；驗證失敗回中文訊息、不帶參數名，且沒有寫入。"""
    item, over, expected = POST_CASES[case]
    h = _admin(make_user)
    fields = _post_fields(item, **over)
    try:
        r = _post(api, h, fields)
        assert r.status_code == 400, r.text
        assert r.json()["message"] == expected
        assert db.execute("SELECT count(*) FROM tour WHERE title = %s", (fields["product_name"],)).fetchone()[0] == 0
    finally:
        # 規則失效時 POST 會寫入 tour 與上傳目錄（測試失敗也不留殘留）；正常情況（400）目錄不存在，_remove_upload_dir 直接略過
        for (tid,) in db.execute("SELECT tour_id FROM tour WHERE title = %s", (fields["product_name"],)).fetchall():
            delete_tour(db, str(tid))
        _remove_upload_dir(fields["product_name"])


def _remove_upload_dir(product_name):
    """POST 成功會在 backend 容器寫 /usr/backend/uploads/products/<sanitizedName>（firebaseUpload.js:36 的規則）；精準刪掉這一個。
    同一次 exec 內先判斷再刪：目錄存在則刪除並回 True；目錄不存在回 False（不算失敗）。
    exec 本身失敗（returncode != 0）會 assert 失敗，因此「不存在」與「執行失敗」分得開。"""
    path = "/usr/backend/uploads/products/" + re.sub(r"[^a-zA-Z0-9一-龥]", "_", product_name)
    assert path.startswith("/usr/backend/uploads/products/p3_"), path
    script = 'if [ -d "$1" ]; then rm -rf -- "$1"; echo __REMOVED__; else echo __NO_DIR__; fi'
    proc = subprocess.run(["docker", "compose", "exec", "-T", "backend", "sh", "-c", script, "_", path],
                          cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert ("__REMOVED__" in proc.stdout) != ("__NO_DIR__" in proc.stdout), proc.stdout
    return "__REMOVED__" in proc.stdout


def test_post_add_accepts_room_title_100_chars(api, db, make_user):
    """房型名稱剛好 100 字（cart_item／order_item.room_type 的上限）新增要成功。"""
    h = _admin(make_user)
    room = {"title": "房" * 100, "capacity": 2, "room_count": 1, "image": "https://img.example.com/r.jpg", "image_desc": "說明"}
    fields = _post_fields("hotel", product_hotel=json.dumps({"facility_desc": "設施", "rooms": [room]}))
    created = False
    try:
        r = _post(api, h, fields)
        created = r.status_code == 201
        assert r.status_code == 201, r.text
        assert db.execute(
            "SELECT count(*) FROM hotel_room hr JOIN hotel h ON h.hotel_id = hr.hotel_id JOIN tour t ON t.tour_id = h.tour_id "
            "WHERE t.title = %s AND hr.title = %s", (fields["product_name"], "房" * 100)).fetchone()[0] == 1
    finally:
        for (tid,) in db.execute("SELECT tour_id FROM tour WHERE title = %s", (fields["product_name"],)).fetchall():
            delete_tour(db, str(tid))
        removed = _remove_upload_dir(fields["product_name"])
        if created:  # 只有 201 才斷言，避免蓋掉原本的失敗
            assert removed, "201 之後應該有上傳目錄可刪"


def test_room_title_100_chars_can_be_added_to_cart(api, db, make_user, make_tour):
    """房型名稱 100 字的房型可以實際加入購物車（cart_item.room_type VARCHAR(100)），不會 500。
    PATCH 建房型是為了模擬真實流程；加入購物車本身不驗證房型存在（hotel_booking 查無房型時會放行）。"""
    h = _admin(make_user)
    guest = make_user()
    t, hotel, _rooms = _hotel_tour(db, make_tour, n=0)
    title = "房" * 100
    body = _body_of(api, h, t["tour_id"])
    body["product_hotel"]["rooms"].append(_new_room(title))
    assert _patch(api, h, t["tour_id"], body).status_code == 200
    start = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    end = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()
    r = api.post(
        f"/api/v1/user/trade/cart/{t['tour_id']}", headers=auth_header(guest), timeout=10,
        json={"type": "backpacker", "item": "hotel", "people": 1, "options": {"start_date": start, "end_date": end, "room_type": title}},
    )
    assert r.status_code in (200, 201), r.text
    row = db.execute(
        "SELECT ci.room_type FROM cart_item ci JOIN cart c ON c.cart_id = ci.cart_id WHERE c.user_id = %s AND ci.tour_id = %s",
        (guest["user_id"], t["tour_id"])).fetchone()
    assert row is not None
    assert row[0] == title and len(row[0]) == 100


# ---- Fix round 2：房型名稱只比同一間飯店、邊界正向案例

def test_patch_new_room_same_title_as_other_hotel_is_200(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, _rooms = _hotel_tour(db, make_tour, n=1)
    other_t, other_hotel, _ = _hotel_tour(db, make_tour, n=0)
    same = f"跨店同名-{_tag()}"
    insert(db, "hotel_room", hotel_id=other_hotel["hotel_id"], title=same, capacity=2, room_count=1)
    body = _body_of(api, h, t["tour_id"])
    body["product_hotel"]["rooms"].append(_new_room(same))
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    assert db.execute("SELECT count(*) FROM hotel_room WHERE hotel_id = %s AND title = %s", (hotel["hotel_id"], same)).fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM hotel_room WHERE hotel_id = %s AND title = %s", (other_hotel["hotel_id"], same)).fetchone()[0] == 1


def test_patch_accepts_boundary_values_travel(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(item="travel")
    body = _body_of(api, h, t["tour_id"])
    body.update(
        product_name=(f"{TEST_TOUR_PREFIX}{_tag()}-" + "名" * 255)[:255], product_slogan="標" * 255, product_country="國" * 100, product_region="區" * 100,
        product_price=2147483647, product_days=2147483647, product_preference1=32767, product_preference2=1, product_preference3=32767,
        product_img2_desc="圖" * 255,
    )
    body["product_detail"].update(feature_desc1="特" * 255, feature_desc2="特" * 255, feature_desc3="特" * 255)
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    row = db.execute("SELECT length(country), length(region), price, days, preference1, preference3, length(title) "
                     "FROM tour WHERE tour_id = %s", (t["tour_id"],)).fetchone()
    assert tuple(row) == (100, 100, 2147483647, 2147483647, 32767, 32767, 255)


def test_patch_accepts_boundary_values_hotel(api, db, make_user, make_tour):
    h = _admin(make_user)
    t, hotel, _rooms = _hotel_tour(db, make_tour, n=1)
    body = _body_of(api, h, t["tour_id"])
    room100 = _new_room("房" * 100)
    room100.update(capacity=2147483647, room_count=2147483647, image_desc="說" * 255)
    body["product_hotel"]["rooms"].append(room100)
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    assert tuple(db.execute("SELECT capacity, room_count FROM hotel_room WHERE hotel_id = %s AND title = %s",
                            (hotel["hotel_id"], "房" * 100)).fetchone()) == (2147483647, 2147483647)


def test_patch_accepts_boundary_values_food(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = _food_tour(db, make_tour)[0]
    body = _body_of(api, h, t["tour_id"])
    body["product_restaurant"]["reservation_limit"] = 2147483647
    body["product_restaurant"]["menu_items"][0]["name"] = "菜" * 255
    r = _patch(api, h, t["tour_id"], body)
    assert r.status_code == 200, r.text
    assert db.execute("SELECT reservation_limit FROM restaurant WHERE tour_id = %s", (t["tour_id"],)).fetchone()[0] == 2147483647


# ---- 上下架：空字串

def test_status_empty_string_is_400_not_500(api, db, make_user, make_tour):
    h = _admin(make_user)
    t = make_tour(status=1)
    r = _patch_status(api, h, [t["tour_id"]], "")
    assert r.status_code == 400, r.text
    assert '"' not in r.json()["message"] and "tour_status" not in r.json()["message"]
    assert _status_of(db, t["tour_id"]) == 1


def test_list_status_empty_string_still_means_no_filter(api, make_user):
    h = _admin(make_user)
    r = api.get(ADMIN, headers=h, params={"status": "", "page": 1, "limit": 1})
    assert r.status_code == 200, r.text


# ---- 併發：鎖

def _blocked(db, pid):
    return [q for (q,) in db.execute("SELECT query FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))", (pid,))]


def test_patch_waits_on_tour_lock_then_succeeds(api, db, make_user, make_tour):
    """holder 持有該 tour 的 FOR UPDATE 不提交：編輯卡在 tour 的 FOR UPDATE 語句，且還沒寫入任何東西；提交後 200。"""
    h = _admin(make_user)
    t = make_tour(status=1)
    body = _body_of(api, h, t["tour_id"])
    body["product_name"] = f"{TEST_TOUR_PREFIX}{_tag()}-edited"
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM tour WHERE tour_id = %s FOR UPDATE", (t["tour_id"],))
        future = pool.submit(_patch, api, h, t["tour_id"], body)
        wait_until_blocked_by(db, holder.info.backend_pid)
        assert not future.done()
        blocked = _blocked(db, holder.info.backend_pid)
        assert any('FROM public."tour"' in q and q.rstrip().endswith("FOR UPDATE") for q in blocked), blocked
        assert _tour_row(db, t["tour_id"])[0] != body["product_name"]
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 200, r.text
    assert _tour_row(db, t["tour_id"])[0] == body["product_name"]


def test_patch_waits_on_hotel_room_lock_then_succeeds(api, db, make_user, make_tour):
    """holder 持有某房型列的 FOR UPDATE：編輯在 tour 之後卡在 hotel_room 的 FOR UPDATE 語句；提交後 200。"""
    h = _admin(make_user)
    t, hotel, rooms = _hotel_tour(db, make_tour, n=1)
    body = _body_of(api, h, t["tour_id"])
    body["product_hotel"]["rooms"][0]["room_count"] = 11
    holder = psycopg.connect(**_db_params())
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        holder.execute("SELECT 1 FROM hotel_room WHERE hotel_room_id = %s FOR UPDATE", (rooms[0]["hotel_room_id"],))
        future = pool.submit(_patch, api, h, t["tour_id"], body)
        wait_until_blocked_by(db, holder.info.backend_pid)
        assert not future.done()
        blocked = _blocked(db, holder.info.backend_pid)
        assert any('FROM public."hotel_room"' in q and q.rstrip().endswith("FOR UPDATE") for q in blocked), blocked
        holder.commit()
        r = future.result(timeout=20)
    finally:
        holder.rollback()
        holder.close()
        pool.shutdown(wait=False)
    assert r.status_code == 200, r.text
    assert db.execute("SELECT room_count FROM hotel_room WHERE hotel_room_id = %s", (rooms[0]["hotel_room_id"],)).fetchone()[0] == 11


# ---- Task 17：圖片上傳 API（POST /product/images）與 /add 的檔案數量上限

IMAGES = f"{ADMIN}/images"
PNG_HEAD = b"\x89PNG\r\n\x1a\n"


def _images_files(names_and_bodies, field="images", mimetype="image/png"):
    return [(field, (name, body, mimetype)) for name, body in names_and_bodies]


def _upload_images(api, headers, files):
    return api.post(IMAGES, headers=headers, files=files, timeout=30)


def _remove_uploaded(r):
    """規則失效而上傳成功（201）時，精準刪掉這次寫入的檔案；其他回應沒有檔案可刪。"""
    if r is not None and r.status_code == 201:
        for d in r.json().get("data", []):
            remove_uploaded_file(d["url"])


KEY_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}_\d{2}_\d{2}\.\d{3}Z-(\d+)-(.+)", re.S)


def _assert_key(url, i, name):
    """url 的最後一段必須是 <ISO 時間>-<序號>-<名稱>（safeKey 會把時間裡的 : 換成 _）；同時驗時間戳、序號與名稱。"""
    last = unquote(url.rsplit("/", 1)[1])
    m = KEY_RE.fullmatch(last)
    assert m, (url, last)
    assert int(m[1]) == i and m[2] == name, (url, i, name, last)


def _raw_multipart(files):
    """瀏覽器的送法：filename 是原始 UTF-8 bytes（requests 預設會改用 filename*=，不是瀏覽器的做法）。files: [(field, filename, mimetype, body)]。"""
    out = b""
    for field, filename, mimetype, body in files:
        out += b'--XXB\r\nContent-Disposition: form-data; name="' + field.encode() + b'"; filename="' + filename.encode("utf-8")
        out += b'"\r\nContent-Type: ' + mimetype.encode() + b"\r\n\r\n" + body + b"\r\n"
    return out + b"--XXB--\r\n"


RAW_HEADERS = {"Content-Type": "multipart/form-data; boundary=XXB"}

def test_upload_images_returns_urls(api, make_user):
    h = _admin(make_user)
    tag = _tag()
    bodies = [(f"p3-{tag}-a.png", PNG_HEAD + b"first-" + tag.encode()), (f"p3-{tag}-b.png", PNG_HEAD + b"second-" + tag.encode())]
    r = None
    try:
        r = _upload_images(api, h, _images_files(bodies))
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["message"] == "上傳成功"
        urls = [d["url"] for d in body["data"]]
        assert len(urls) == 2 and all(set(d) == {"url"} for d in body["data"])
        for i, (url, (name, content)) in enumerate(zip(urls, bodies)):  # 順序同上傳順序
            assert url.startswith(f"{API_BASE}/uploads/products/images/"), url
            _assert_key(url, i, name)
            got = requests.get(url, timeout=10)
            assert got.status_code == 200
            assert got.content == content
    finally:
        _remove_uploaded(r)


def test_upload_11_images_is_400(api, make_user):
    h = _admin(make_user)
    tag = _tag()
    files = _images_files([(f"p3-{tag}-{i}.png", PNG_HEAD + bytes([i])) for i in range(11)])
    r = None
    try:
        r = _upload_images(api, h, files)
        assert r.status_code == 400, r.text
        assert r.json()["message"] == "一次最多上傳 10 張圖片"
    finally:
        _remove_uploaded(r)


def test_upload_10_images_is_201(api, make_user):
    h = _admin(make_user)
    tag = _tag()
    r = None
    try:
        r = _upload_images(api, h, _images_files([(f"p3-{tag}-{i}.png", PNG_HEAD + bytes([i])) for i in range(10)]))
        assert r.status_code == 201, r.text
        assert len(r.json()["data"]) == 10
    finally:
        _remove_uploaded(r)


def test_upload_6mb_is_400(api, make_user):
    h = _admin(make_user)
    r = None
    try:
        r = _upload_images(api, h, _images_files([(f"p3-{_tag()}-big.png", PNG_HEAD + b"\0" * (6 * 1024 * 1024))]))
        assert r.status_code == 400, r.text
        assert r.json()["message"] == "圖片太大，請小於 5MB"
    finally:
        _remove_uploaded(r)


def test_upload_non_image_is_400(api, make_user):
    h = _admin(make_user)
    r = None
    try:
        r = _upload_images(api, h, _images_files([(f"p3-{_tag()}-x.txt", b"hello")], mimetype="text/plain"))
        assert r.status_code == 400, r.text
        assert r.json()["message"] == "只允許上傳圖片格式"
    finally:
        _remove_uploaded(r)


def test_upload_without_files_is_400(api, make_user):
    h = _admin(make_user)
    r = api.post(IMAGES, headers=h, json={})  # 不是 multipart
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "請選擇要上傳的圖片"
    r = _upload_images(api, h, {"x": (None, "1")})  # multipart 但沒有檔案
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "請選擇要上傳的圖片"


def test_upload_wrong_field_name_is_400(api, make_user):
    h = _admin(make_user)
    r = None
    try:
        r = _upload_images(api, h, _images_files([(f"p3-{_tag()}-a.png", PNG_HEAD)], field="photos"))
        assert r.status_code == 400, r.text
        assert r.json()["message"] == "不支援的檔案欄位"
    finally:
        _remove_uploaded(r)


def test_upload_filename_cannot_escape_images_dir(api, make_user):
    h = _admin(make_user)
    tag = _tag()
    r = None
    try:
        r = _upload_images(api, h, _images_files([(f"../../p3-{tag}-x.png", PNG_HEAD + b"x"), (f"a/../..\\p3-{tag}-y.png", PNG_HEAD + b"y")]))
        assert r.status_code == 201, r.text
        urls = [d["url"] for d in r.json()["data"]]
        for i, (url, name) in enumerate(zip(urls, [f"p3-{tag}-x.png", f"p3-{tag}-y.png"])):
            assert url.startswith(f"{API_BASE}/uploads/products/images/"), url
            _assert_key(url, i, name)
            path = url[len(API_BASE):]
            assert ".." not in path.split("/")
            assert requests.get(url, timeout=10).status_code == 200
    finally:
        _remove_uploaded(r)


def test_upload_images_denied_role_writes_nothing(api, make_user):
    """沒有 product:write 的角色送有效圖片：403，且沒有檔案被寫入（守衛在 multer 之前）。"""
    before = uploaded_files()
    r = _upload_images(api, auth_header(make_user(role="marketing")), _images_files([(f"p3-{_tag()}-a.png", PNG_HEAD)]))
    try:
        assert r.status_code == 403, r.text
        assert r.json()["message"] == "您沒有權限進行此操作"
        assert uploaded_files() == before
    finally:
        _remove_uploaded(r)  # 守衛失效時才會有檔案


def test_upload_same_name_files_do_not_overwrite(api, make_user):
    """同一請求內同名、內容不同的兩張圖：key 帶序號，兩個網址不同，各自取回自己的內容。"""
    h = _admin(make_user)
    name = f"p3-{_tag()}-same.png"
    bodies = [PNG_HEAD + b"first", PNG_HEAD + b"second"]
    r = None
    try:
        r = _upload_images(api, h, _images_files([(name, b) for b in bodies]))
        assert r.status_code == 201, r.text
        urls = [d["url"] for d in r.json()["data"]]
        assert len(set(urls)) == 2, urls
        for i, (url, content) in enumerate(zip(urls, bodies)):
            _assert_key(url, i, name)
            got = requests.get(url, timeout=10)
            assert got.status_code == 200 and got.content == content
    finally:
        _remove_uploaded(r)


def test_upload_just_under_5mb_is_201(api, make_user):
    h = _admin(make_user)
    body = PNG_HEAD + b"\0" * (5 * 1024 * 1024 - 1024 - len(PNG_HEAD))
    r = None
    try:
        r = _upload_images(api, h, _images_files([(f"p3-{_tag()}-near5mb.png", body)]))
        assert r.status_code == 201, r.text
        got = requests.get(r.json()["data"][0]["url"], timeout=30)
        assert got.status_code == 200 and got.content == body
    finally:
        _remove_uploaded(r)


def test_upload_chinese_filename_is_kept(api, make_user):
    """瀏覽器送 filename="風景.png"（原始 UTF-8 bytes）：multer 預設以 latin1 解碼，url 不可變成一串底線。"""
    h = _admin(make_user)
    name = f"p3-{_tag()}-風景.png"
    body = PNG_HEAD + b"cn"
    r = None
    try:
        r = api.post(IMAGES, headers={**h, **RAW_HEADERS}, data=_raw_multipart([("images", name, "image/png", body)]))
        assert r.status_code == 201, r.text
        url = r.json()["data"][0]["url"]
        _assert_key(url, 0, name)
        got = requests.get(url, timeout=10)
        assert got.status_code == 200 and got.content == body
    finally:
        _remove_uploaded(r)


@pytest.mark.parametrize("stem", ["L" * 260, "景" * 100], ids=["ascii-260", "cjk-300-bytes"])
def test_upload_long_filename_is_truncated_not_500(api, make_user, stem):
    """超長檔名：截斷檔名主體並保留副檔名，回 201，url 最後一段（UTF-8）不超過 255 bytes。"""
    h = _admin(make_user)
    r = None
    try:
        r = api.post(IMAGES, headers={**h, **RAW_HEADERS}, data=_raw_multipart([("images", f"p3-{_tag()}-{stem}.png", "image/png", PNG_HEAD + b"long")]))
        assert r.status_code == 201, r.text
        url = r.json()["data"][0]["url"]
        last = unquote(url.rsplit("/", 1)[1])
        assert len(last.encode("utf-8")) <= 255, len(last.encode("utf-8"))
        assert last.endswith(".png") and KEY_RE.fullmatch(last), last
        assert requests.get(url, timeout=10).status_code == 200
    finally:
        _remove_uploaded(r)


def test_upload_long_ascii_filename_keeps_head_and_ext_and_is_exactly_255_bytes(api, make_user):
    """ASCII 超長檔名：名稱以 p3-<tag>- 加原主體開頭、副檔名保留，最後一段剛好 255 bytes（截到上限，不多砍）。"""
    h = _admin(make_user)
    head = f"p3-{_tag()}-"
    r = None
    try:
        r = _upload_images(api, h, _images_files([(head + "L" * 260 + ".png", PNG_HEAD + b"long")]))
        assert r.status_code == 201, r.text
        last = unquote(r.json()["data"][0]["url"].rsplit("/", 1)[1])
        m = KEY_RE.fullmatch(last)
        assert m and int(m[1]) == 0, last
        name = m[2]
        assert name.startswith(head + "L") and name.endswith("L.png") and set(name[len(head):-4]) == {"L"}, name
        assert len(last.encode("utf-8")) == 255, len(last.encode("utf-8"))
    finally:
        _remove_uploaded(r)


def test_upload_16000_char_ascii_filename_is_201(api, make_user):
    h = _admin(make_user)
    r = None
    try:
        r = _upload_images(api, h, _images_files([(f"p3-{_tag()}-" + "L" * 16000 + ".png", PNG_HEAD + b"huge")]))
        assert r.status_code == 201, r.text
        last = unquote(r.json()["data"][0]["url"].rsplit("/", 1)[1])
        assert len(last.encode("utf-8")) == 255 and last.endswith(".png"), len(last)
    finally:
        _remove_uploaded(r)


MALFORMED_MESSAGE = "上傳資料格式不正確"


@pytest.mark.parametrize("path", ["/images", "/add"])
def test_multipart_without_boundary_is_400(api, make_user, path):
    r = api.post(f"{ADMIN}{path}", headers={**_admin(make_user), "Content-Type": "multipart/form-data"}, data=b"abc")
    assert r.status_code == 400, r.text
    assert r.json()["message"] == MALFORMED_MESSAGE


@pytest.mark.parametrize("path", ["/images", "/add"])
def test_truncated_multipart_is_400(api, make_user, path):
    """body 在檔案內容中途結束（沒有結尾的 boundary）。"""
    field = "images" if path == "/images" else "product_cover_image"
    body = _raw_multipart([(field, "p3-truncated.png", "image/png", PNG_HEAD + b"abc")])
    body = body[: body.index(b"abc") + 3]
    before = uploaded_files()
    r = api.post(f"{ADMIN}{path}", headers={**_admin(make_user), **RAW_HEADERS}, data=body)
    try:
        assert r.status_code == 400, r.text
        assert r.json()["message"] == MALFORMED_MESSAGE
        assert uploaded_files() == before
    finally:
        _remove_uploaded(r)


@pytest.mark.parametrize("path", ["/images", "/add"])
def test_multipart_mixed_is_400(api, make_user, path):
    """multipart 但不是 form-data（busboy 丟 Unsupported content type）：400，不是 500。"""
    before = uploaded_files()
    body = _raw_multipart([("images", "p3-mixed.png", "image/png", PNG_HEAD + b"abc")])
    r = api.post(f"{ADMIN}{path}", headers={**_admin(make_user), "Content-Type": "multipart/mixed; boundary=XXB"}, data=body)
    try:
        assert r.status_code == 400, r.text
        assert r.json()["message"] == MALFORMED_MESSAGE
        assert uploaded_files() == before
    finally:
        _remove_uploaded(r)


# controller 的單元層級測試：在 backend 容器內用假的 storage 與 res 直接呼叫 post_productImages
CONTROLLER_HARNESS = r"""
const storage = require('/usr/backend/src/utils/storage');
const { post_productImages } = require('/usr/backend/src/controllers/product.js');
(async () => {
  if (cfg.frozen) Date.prototype.toISOString = () => '2026-01-01T00:00:00.000Z';
  const uploaded = [], removed = [];
  storage.upload = async (buffer, key) => {
    if (cfg.failAt === uploaded.length) throw new Error('disk full');
    uploaded.push(key);
    return 'http://x/uploads/' + key;
  };
  storage.remove = async (url) => {
    removed.push(url);
    if (cfg.removeFails) throw new Error('remove failed');
  };
  const req = { files: cfg.names.map((n) => ({ originalname: n, buffer: Buffer.from('x'), mimetype: 'image/png' })) };
  const out = { status: null, nextError: null };
  const res = { status(s) { out.status = s; return this; }, json(b) { out.body = b; } };
  const t0 = process.hrtime.bigint();
  await post_productImages(req, res, (e) => { out.nextError = e && e.message; });
  out.elapsedMs = Number(process.hrtime.bigint() - t0) / 1e6;
  out.uploaded = uploaded;
  out.removed = removed;
  console.log(JSON.stringify(out));
  process.exit(0);
})();
"""


def _run_controller(**cfg):
    script = f"const cfg = {json.dumps(cfg)};\n" + CONTROLLER_HARNESS
    proc = subprocess.run(["docker", "compose", "exec", "-T", "backend", "node", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().split("\n")[-1])


@pytest.mark.parametrize("remove_fails", [False, True], ids=["remove-ok", "remove-fails"])
def test_post_product_images_removes_written_files_on_failure(remove_fails):
    """第 3 張寫入失敗：前兩張已寫入的檔案逐一回收；回收本身失敗只記 log，不蓋掉原本的錯誤。"""
    out = _run_controller(names=["a.png", "b.png", "c.png"], failAt=2, removeFails=remove_fails)
    assert out["status"] is None
    assert out["nextError"] == "disk full"
    assert len(out["uploaded"]) == 2
    assert out["removed"] == ["http://x/uploads/" + k for k in out["uploaded"]]


@pytest.mark.parametrize(
    "original, expected",
    [
        ("../../x.png", "x.png"),
        ("a\\b\\c.png", "c.png"),
        ("dir/sub/d.png", "d.png"),
        ("e\x00\x1f\x7f.png", "e.png"),
        ("a/..", "image"),
        ("..", "image"),
        ("\x01\x02", "image"),
        ("", "image"),
        ("caf\u00e9.png", "caf\u00e9.png"),  # 真正的 latin1 檔名（單一 0xE9）：還原成 UTF-8 會得到 U+FFFD，保持原樣
        ("風景.png".encode("utf-8").decode("latin1"), "風景.png"),  # 瀏覽器送的 UTF-8 bytes 被 busboy 以 latin1 解碼：還原；bytes 含 0x80-0x9f（景 = e6 99 af）
        ("a\u0085b\u009fc.png", "abc.png"),  # C1 控制字元
        ("a\u202ab\u202ec\u2066d\u2069e.png", "abcde.png"),  # 雙向控制字元（\u202a-\u202e、\u2066-\u2069）
        ("X" * 300, "X" * 228),  # 無副檔名：截到 255 - 27 bytes
        ("a" * 300 + "." + "b" * 20, "a" * 228),  # 副檔名超過 16 bytes：不保留，整個名稱截斷
        ("." + "a" * 300, "." + "a" * 227),  # 以點開頭：沒有副檔名
        ("L" * 300 + ".png", "L" * 224 + ".png"),  # 有副檔名：保留
        ("景" * 100 + ".png", "景" * 74 + ".png"),  # 多位元組：228 - 4 = 224 bytes，每字 3 bytes，最多 74 字（222 bytes）
    ],
)
def test_post_product_images_sanitizes_original_name(original, expected):
    """controller 自己取 basename、去掉 / \\ 與控制字元，空名稱給預設名稱（不依賴 busboy 的行為）。"""
    out = _run_controller(names=[original])
    assert out["status"] == 201, out
    parts = out["uploaded"][0].split("/")
    assert parts[:2] == ["products", "images"] and len(parts) == 3, out["uploaded"]
    m = re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z-0-(.*)", parts[2], re.S)
    assert m and m[1] == expected, (parts[2], expected)
    assert len(parts[2].encode("utf-8")) <= 255


def test_fit_upload_name_is_linear_for_16000_char_name():
    """16000 字的檔名：截斷在線性時間內完成（寬鬆上限 200ms；逐字 pop 加 join 的實作要數秒）。"""
    out = _run_controller(names=["L" * 16000 + ".png"])
    assert out["status"] == 201, out
    assert len(out["uploaded"][0].encode("utf-8")) <= len("products/images/") + 255
    assert out["elapsedMs"] < 200, out["elapsedMs"]


def test_post_product_images_same_name_keys_are_sequential_within_same_millisecond():
    """時間戳凍結（模擬同一毫秒）：10 張同名檔的 key 仍互不相同，序號依序 0..9。"""
    out = _run_controller(names=["same.png"] * 10, frozen=True)
    assert out["status"] == 201, out
    assert len(set(out["uploaded"])) == 10, out["uploaded"]
    assert out["uploaded"] == [f"products/images/2026-01-01T00:00:00.000Z-{i}-same.png" for i in range(10)]


def test_add_product_extra_file_is_400(api, db, make_user):
    """回歸：/add 在十個欄位之外多送一個檔 → 400。files 上限（10）由 busboy 在第 11 個檔觸發 LIMIT_FILE_COUNT，與欄位 maxCount 無關。"""
    h = _admin(make_user)
    fields = _post_fields("travel")
    images = ["product_cover_image", *[f"product_img{i}" for i in range(1, 7)], *[f"feature_img{i}" for i in range(1, 4)]]
    files = [(k, (None, v)) for k, v in fields.items()]
    files += [(k, (f"{k}.png", PNG_HEAD, "image/png")) for k in images]
    files.append(("extra_img", ("extra.png", PNG_HEAD, "image/png")))
    try:
        r = api.post(f"{ADMIN}/add", headers=h, files=files, timeout=20)
        assert r.status_code == 400, r.text
        assert r.json()["message"] == "一次最多上傳 10 張圖片"
    finally:
        # 上限失效時 POST 會成功寫入 tour 與上傳目錄：一併清掉
        for (tid,) in db.execute("SELECT tour_id FROM tour WHERE title = %s", (fields["product_name"],)).fetchall():
            delete_tour(db, str(tid))
        _remove_upload_dir(fields["product_name"])
