"""P6a Task 11：後台訂單列表與詳情（唯讀、單一語句、LIKE 跳脫、台北日曆日、穩定排序、used_point）。"""
import uuid

import pytest
from conftest import (
    auth_header,
    notify,
    ready_order,
    refund,
    start_payment,
    success_notify,
)

ADMIN_ORDERS = "/api/v1/admin/orders"
NOT_FOUND = "查無此訂單項目"
LIST_KEYS = {
    "order_id", "created_at", "payment_status", "status_label", "payment_in_progress", "is_overdue",
    "deadline", "payable", "member", "first_item_title",
}  # fmt: skip


def _list(api, admin, **params):
    return api.get(ADMIN_ORDERS, headers=auth_header(admin), params=params)


def _data(r):
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _detail(api, admin, order_id):
    return api.get(f"{ADMIN_ORDERS}/{order_id}", headers=auth_header(admin))


def _set_points(db, user, points):
    db.execute("UPDATE user_level SET travel_point = %s WHERE user_id = %s", (points, user["user_id"]))


def _two_payments(db, request, user, order_id):
    """兩筆 created_at 相同的付款；先插 id 較大的（失敗），再插 id 較小的（成功）。回傳 (小 id, 大 id)。"""
    small, big = sorted([str(uuid.uuid4()), str(uuid.uuid4())])
    sql = (
        "INSERT INTO payment (payment_id, user_id, order_id, payment_method, payment_status, result_time, created_at) "
        "VALUES (%s, %s, %s, 'credit_card', %s, %s, '2026-01-10 10:00+00')"
    )
    db.execute(sql, (big, user["user_id"], order_id, 0, "2026-01-10 10:01+00"))
    db.execute(sql, (small, user["user_id"], order_id, 1, "2026-01-10 10:01+00"))
    # make_order 的清理不刪 payment；測試結束先刪，免得 DELETE orders 撞 FK
    request.addfinalizer(lambda: db.execute("DELETE FROM payment WHERE order_id = %s", (order_id,)))
    return small, big


# ------------------------------------------------------------------ 列表


def test_admin_orders_list_fields(api, db, make_user, make_tour, make_order):
    admin, user, tour = make_user(role="admin"), make_user(), make_tour()
    order = make_order(user, tour["tour_id"], payment_status=1)
    d = _data(_list(api, admin, keyword=user["email"]))
    assert d["total"] == 1
    row = d["data"][0]
    assert set(row) == LIST_KEYS
    assert row["order_id"] == order["order_id"]
    assert row["status_label"] == "已付款"
    assert row["payable"] == 1000
    assert row["first_item_title"] == tour["title"]
    assert row["member"] == {"name": "P0 測試", "email": user["email"]}
    assert row["is_overdue"] is False and row["payment_in_progress"] is False


def test_admin_orders_list_payable_uses_discount(api, db, make_user, make_tour):
    """列表 payable 取自 computePayable：點數 50 折 40，應付 960（不是 total_price 1000）；退款後同樣 960。"""
    admin, user = make_user(role="admin"), make_user()
    _set_points(db, user, 100)
    user, order_id = ready_order(api, db, make_user, make_tour, {"type": "point", "used_point": 50}, user=user)
    d = _data(_list(api, admin, keyword=user["email"]))
    assert [o["order_id"] for o in d["data"]] == [order_id]
    assert d["data"][0]["payable"] == 960
    mon, amt, _ = start_payment(api, user, order_id)
    assert notify(api, success_notify(mon, amt)).status_code == 200
    assert _data(_list(api, admin, keyword=user["email"]))["data"][0]["payable"] == 960
    assert refund(api, admin, order_id).status_code == 200
    d = _data(_list(api, admin, keyword=user["email"]))
    assert d["data"][0]["status_label"] == "已退款"
    assert d["data"][0]["payable"] == 960


def test_admin_orders_filter_status_multi(api, db, make_user, make_tour, make_order):
    admin, user, tour = make_user(role="admin"), make_user(), make_tour()
    for status in (-1, 0, 1, 2):
        make_order(user, tour["tour_id"], payment_status=status)
    d = _data(_list(api, admin, keyword=user["email"], payment_status="0,1"))
    assert d["total"] == 2
    assert sorted(o["payment_status"] for o in d["data"]) == [0, 1]
    d = _data(_list(api, admin, keyword=user["email"], payment_status="-1"))
    assert [o["payment_status"] for o in d["data"]] == [-1]
    assert _data(_list(api, admin, keyword=user["email"]))["total"] == 4


def test_admin_orders_keyword_order_prefix_or_email(api, db, make_user, make_tour, make_order):
    admin, user, tour = make_user(role="admin"), make_user(), make_tour()
    order_id = make_order(user, tour["tour_id"], payment_status=1)["order_id"]
    for kw in (order_id[:8], order_id[:13].upper()):
        d = _data(_list(api, admin, keyword=kw, limit=50))
        assert order_id in {o["order_id"] for o in d["data"]}, kw
        assert all(o["order_id"].startswith(kw.lower()) or kw.lower() in o["member"]["email"] for o in d["data"])
    # 訂單編號只比對前綴：取中段不會命中
    assert order_id not in {o["order_id"] for o in _data(_list(api, admin, keyword=order_id[9:17], limit=50))["data"]}
    # email 任意片段、不分大小寫
    d = _data(_list(api, admin, keyword=user["email"].split("@")[0].upper()))
    assert [o["order_id"] for o in d["data"]] == [order_id]


def test_admin_orders_keyword_underscore_is_literal(api, db, make_user, make_tour, make_order):
    """Review Focus 3：keyword 的 _ 與 % 是字面值。"""
    admin, tour = make_user(role="admin"), make_tour()
    tag = uuid.uuid4().hex[:8]
    user_a = make_user(email=f"p0-{tag}_a@example.com")
    user_b = make_user(email=f"p0-{tag}xa@example.com")
    order_a = make_order(user_a, tour["tour_id"], payment_status=1)["order_id"]
    make_order(user_b, tour["tour_id"], payment_status=1)
    d = _data(_list(api, admin, keyword=f"{tag}_a"))
    assert [o["order_id"] for o in d["data"]] == [order_a]
    assert d["total"] == 1
    d = _data(_list(api, admin, keyword=f"{tag}%a"))
    assert d["total"] == 0 and d["data"] == []


def test_admin_orders_date_filter_uses_taipei_day(api, db, make_user, make_tour, make_order):
    """Review Focus 4：日期以 Asia/Taipei 的日曆日為準。15:30Z 是台北 1/10 23:30；16:30Z 是台北 1/11 00:30。"""
    admin, user, tour = make_user(role="admin"), make_user(), make_tour()
    early = make_order(user, tour["tour_id"], payment_status=1)["order_id"]
    late = make_order(user, tour["tour_id"], payment_status=1)["order_id"]
    db.execute("UPDATE orders SET created_at = '2026-01-10 15:30+00' WHERE order_id = %s", (early,))
    db.execute("UPDATE orders SET created_at = '2026-01-10 16:30+00' WHERE order_id = %s", (late,))
    d = _data(_list(api, admin, keyword=user["email"], date_from="2026-01-10", date_to="2026-01-10"))
    assert [o["order_id"] for o in d["data"]] == [early]
    assert d["total"] == 1
    d = _data(_list(api, admin, keyword=user["email"], date_from="2026-01-11", date_to="2026-01-11"))
    assert [o["order_id"] for o in d["data"]] == [late]
    # 單邊：只帶 date_from／只帶 date_to
    only_from = _data(_list(api, admin, keyword=user["email"], date_from="2026-01-11"))
    assert [o["order_id"] for o in only_from["data"]] == [late] and only_from["total"] == 1
    only_to = _data(_list(api, admin, keyword=user["email"], date_to="2026-01-10"))
    assert [o["order_id"] for o in only_to["data"]] == [early] and only_to["total"] == 1
    from_covers_both = _data(_list(api, admin, keyword=user["email"], date_from="2026-01-10"))
    assert {o["order_id"] for o in from_covers_both["data"]} == {early, late}
    to_covers_both = _data(_list(api, admin, keyword=user["email"], date_to="2026-01-11"))
    assert {o["order_id"] for o in to_covers_both["data"]} == {early, late}


def test_admin_orders_total_matches_and_stable_order(api, db, make_user, make_tour, make_order):
    admin, user, tour = make_user(role="admin"), make_user(), make_tour()
    ids = [make_order(user, tour["tour_id"], payment_status=1)["order_id"] for _ in range(3)]
    # 依 order_id 由大到小逐筆 UPDATE：實體順序與 order_id 順序相反，沒有 tie-break 就會排錯
    for oid in sorted(ids, reverse=True):
        db.execute("UPDATE orders SET created_at = '2026-01-10 10:00+00' WHERE order_id = %s", (oid,))
    p1 = _data(_list(api, admin, keyword=user["email"], limit=2, page=1))
    p2 = _data(_list(api, admin, keyword=user["email"], limit=2, page=2))
    assert p1["total"] == p2["total"] == 3
    assert [o["order_id"] for o in p1["data"]] + [o["order_id"] for o in p2["data"]] == sorted(ids)


def test_admin_orders_page_past_end_keeps_total(api, db, make_user, make_tour, make_order):
    """Review Focus 2：翻過最後一頁，data 為空但 total 仍正確。"""
    admin, user, tour = make_user(role="admin"), make_user(), make_tour()
    for _ in range(3):
        make_order(user, tour["tour_id"], payment_status=1)
    d = _data(_list(api, admin, keyword=user["email"], limit=2, page=5))
    assert d == {"data": [], "total": 3}


def test_admin_orders_overdue_flag_not_written(api, db, make_user, make_tour, make_order):
    admin, user, tour = make_user(role="admin"), make_user(), make_tour()
    order_id = make_order(user, tour["tour_id"], payment_status=-1)["order_id"]
    db.execute("UPDATE orders SET created_at = now() - make_interval(mins => 61) WHERE order_id = %s", (order_id,))
    row = _data(_list(api, admin, keyword=user["email"]))["data"][0]
    assert row["is_overdue"] is True
    assert _data(_detail(api, admin, order_id)).get("is_overdue") is True
    assert db.execute("SELECT payment_status FROM orders WHERE order_id = %s", (order_id,)).fetchone()[0] == -1
    assert db.execute("SELECT payment_status FROM order_item WHERE order_id = %s", (order_id,)).fetchone()[0] == -1


def test_admin_orders_first_item_null_ok(api, db, make_user, make_tour, make_order):
    admin, user, tour = make_user(role="admin"), make_user(), make_tour()
    order = make_order(user, tour["tour_id"], payment_status=1)
    db.execute("DELETE FROM order_item WHERE order_item_id = %s", (order["order_item_id"],))
    d = _data(_list(api, admin, keyword=user["email"]))
    assert d["total"] == 1
    assert d["data"][0]["first_item_title"] is None
    assert _detail(api, admin, order["order_id"]).status_code == 200


@pytest.mark.parametrize("status", ["5", "abc", "1,,2", "1,x", "", " 1"])
def test_admin_orders_bad_status_is_400(api, make_user, status):
    r = _list(api, make_user(role="admin"), payment_status=status)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "「訂單狀態」不是系統提供的選項"


def test_admin_orders_date_range_reversed_is_400(api, make_user):
    r = _list(api, make_user(role="admin"), date_from="2026-02-01", date_to="2026-01-01")
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "「建立日期起」不可晚於「建立日期迄」"


@pytest.mark.parametrize("params, label", [({"date_from": "2026-02-30"}, "建立日期起"), ({"date_to": "x"}, "建立日期迄")])
def test_admin_orders_bad_date_is_400(api, make_user, params, label):
    r = _list(api, make_user(role="admin"), **params)
    assert r.status_code == 400, r.text
    assert r.json()["message"] == f"「{label}」必須是 YYYY-MM-DD 的合法日期"


# ------------------------------------------------------------------ 詳情


def test_admin_order_detail_full(api, db, make_user, make_tour):
    admin, user = make_user(role="admin"), make_user()
    _set_points(db, user, 100)
    tour = make_tour()
    user, order_id = ready_order(api, db, make_user, make_tour, {"type": "point", "used_point": 50}, user=user, tour=tour)
    d = _data(_detail(api, admin, order_id))
    db_payment_type = db.execute("SELECT payment_type FROM orders WHERE order_id = %s", (order_id,)).fetchone()[0]
    assert d["order_id"] == order_id
    assert d["status_label"] == "待付款"
    assert d["shipping"] == {"address": "台北市測試路1號", "phone": "0912345678", "payment_type": db_payment_type}
    assert d["money"]["discount_type"] == "point" and d["money"]["discount_amount"] == 40
    assert d["money"]["payable"] == 960
    assert len(d["items"]) == 1 and d["payments"] == []
    assert set(d["items"][0]) == {
        "order_item_id", "tour_id", "title", "cover_image", "quantity", "start_date", "end_date",
        "room_type", "total_price", "discount_price",
    }  # fmt: skip
    assert d["items"][0]["tour_id"] == tour["tour_id"]
    assert d["discount"]["used_point"] == 50 and d["discount"]["coupon"] is None
    assert [p["type"] for p in d["point_records"]] == ["減少_確認中"]
    assert set(d["point_records"][0]) == {"point_id", "created_at", "type", "point"}
    assert d["member"] == {"user_id": user["user_id"], "name": "P0 測試", "email": user["email"]}


def test_admin_order_detail_coupon(api, db, make_user, make_tour, make_coupon):
    admin, user = make_user(role="admin"), make_user()
    coupon = make_coupon(user, discount=100)
    user, order_id = ready_order(
        api, db, make_user, make_tour, {"type": "coupon", "coupon_id": coupon["coupon_id"]}, user=user
    )  # fmt: skip
    d = _data(_detail(api, admin, order_id))
    assert d["discount"]["coupon"] == {"code": coupon["code"], "discount": 100, "status": -1}
    assert d["discount"]["used_point"] == 0 and d["point_records"] == []


def test_admin_order_detail_paid_used_point(api, db, make_user, make_tour):
    admin, user = make_user(role="admin"), make_user()
    _set_points(db, user, 100)
    user, order_id = ready_order(api, db, make_user, make_tour, {"type": "point", "used_point": 50}, user=user)
    mon, amt, _ = start_payment(api, user, order_id)
    assert notify(api, success_notify(mon, amt)).status_code == 200
    d = _data(_detail(api, admin, order_id))
    assert d["discount"]["used_point"] == 50
    assert "減少" in {p["type"] for p in d["point_records"]}
    assert [p["result"] for p in d["payments"]] == ["成功"]
    assert set(d["payments"][0]) == {"payment_id", "created_at", "result_time", "result", "payment_method"}

    assert refund(api, admin, order_id).status_code == 200
    d = _data(_detail(api, admin, order_id))
    assert d["status_label"] == "已退款"
    assert d["discount"]["used_point"] == 50
    back = [p for p in d["point_records"] if p["type"] == "退款退回"]
    assert [p["point"] for p in back] == [50]
    assert d["money"] == {
        "total_price": 1000, "promo_subtotal": 1000, "discount_amount": 40, "payable": 960, "discount_type": "point",
    }  # fmt: skip


def test_admin_order_detail_refunded_no_discount_money(api, db, make_user, make_tour):
    """無折扣訂單付款後退款：money 走已退款分支，discount_type 為 none（DB 為 NULL，不可直接輸出）。"""
    admin = make_user(role="admin")
    user, order_id = ready_order(api, db, make_user, make_tour)
    mon, amt, _ = start_payment(api, user, order_id)
    assert notify(api, success_notify(mon, amt)).status_code == 200
    assert refund(api, admin, order_id).status_code == 200
    d = _data(_detail(api, admin, order_id))
    assert d["status_label"] == "已退款"
    assert d["money"] == {
        "total_price": 1000, "promo_subtotal": 1000, "discount_amount": 0, "payable": 1000, "discount_type": "none",
    }  # fmt: skip


def test_admin_order_detail_refunded_coupon_is_null_known_gap(api, db, make_user, make_tour, make_coupon):
    """已知缺口（spec §13 第 11 點，之後處理）：已退款的優惠券訂單，discount.coupon 為 null。

    refundOrder（backend utils/trade.js）把 user_coupon.order_id 清成 NULL 以釋放券，
    後台詳情以 user_coupon.order_id 反查，所以退款後查不到是哪張券。這支測試鎖定現況；
    日後改成保留折扣紀錄時，這裡要跟著改。
    """
    admin, user = make_user(role="admin"), make_user()
    coupon = make_coupon(user, discount=100)
    user, order_id = ready_order(
        api, db, make_user, make_tour, {"type": "coupon", "coupon_id": coupon["coupon_id"]}, user=user
    )  # fmt: skip
    mon, amt, _ = start_payment(api, user, order_id)
    assert amt == 900  # 實付：tour 1000 - 券 100（金流端的金額，不是後台詳情的回應）
    assert notify(api, success_notify(mon, amt)).status_code == 200
    assert _data(_detail(api, admin, order_id))["discount"]["coupon"]["code"] == coupon["code"]
    assert refund(api, admin, order_id).status_code == 200
    d = _data(_detail(api, admin, order_id))
    assert d["status_label"] == "已退款"
    assert d["discount"]["coupon"] is None
    # money 不受影響（spec §13 第 11 點）：仍以券折抵後的金額計算，discount_type 為 coupon
    assert d["money"] == {
        "total_price": 1000, "promo_subtotal": 1000, "discount_amount": coupon["discount"], "payable": amt,
        "discount_type": "coupon",
    }  # fmt: skip
    assert d["money"]["payable"] == 900


def test_admin_order_detail_payments_tie_break(request, api, db, make_user, make_tour, make_order):
    admin, user, tour = make_user(role="admin"), make_user(), make_tour()
    order_id = make_order(user, tour["tour_id"], payment_status=0)["order_id"]
    small, big = _two_payments(db, request, user, order_id)
    d = _data(_detail(api, admin, order_id))
    assert [p["payment_id"] for p in d["payments"]] == [small, big]


def test_admin_order_detail_404(api, make_user):
    r = _detail(api, make_user(role="admin"), uuid.uuid4())
    assert r.status_code == 404, r.text
    assert r.json()["message"] == NOT_FOUND


def test_admin_order_detail_bad_uuid_is_400(api, make_user):
    r = _detail(api, make_user(role="admin"), "not-a-uuid")
    assert r.status_code == 400, r.text
    assert r.json()["message"] == "「訂單編號」必須是有效的 UUID 格式"
