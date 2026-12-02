"""後台訂單頁：列表篩選與分頁、詳情、退款、取消（P6a Task 13）。

寫入一律只對 make_user 建立的帳號（GC9）。以新會員的 email 當 keyword 隔離資料。
斷言「不存在」前先等載入完成才會出現的錨點；篩選清空後要斷言該次請求是 200 且不帶空字串參數。
"""

import json
import re
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import FRONTEND_BASE, login_token

# 與 TEST_PASSWORD_HASH 不同的 bcrypt 形狀字串：pwv（密碼指紋）因此不符
OTHER_PASSWORD_HASH = "$2b$10$Gv8aWHvXWoOcP9b.gyVTl.vEznO/bXW1hLig..ZaTtEgRMmJGuIlH"
TODAY_NOON = "((now() AT TIME ZONE 'Asia/Taipei')::date + time '12:00') AT TIME ZONE 'Asia/Taipei'"


@pytest.fixture(autouse=True)
def _short_timeout(page: Page):
    page.set_default_timeout(10_000)


def _login(page: Page, user: dict) -> None:
    token = login_token(user)
    page.add_init_script(
        f"localStorage.setItem('authToken', {json.dumps(token)}); localStorage.setItem('userName', 'e2e-user');"
    )


def _open(page: Page, hash_path: str) -> None:
    page.goto(f"{FRONTEND_BASE}/{hash_path}", wait_until="domcontentloaded")


def _is_list_request(r) -> bool:
    return r.request.method == "GET" and urlparse(r.url).path.endswith("/admin/orders")


KNOWN_LIST_PARAMS = {"page", "limit", "payment_status", "keyword", "date_from", "date_to"}


def _query(response) -> dict:
    q = parse_qs(urlparse(response.url).query, keep_blank_values=True)
    # 不送未知參數（前端只會送這六個 key）
    assert set(q) <= KNOWN_LIST_PARAMS, f"unknown query keys: {set(q) - KNOWN_LIST_PARAMS}"
    return q


def _open_list(page: Page) -> None:
    with page.expect_response(_is_list_request) as info:
        _open(page, "#/admin/manage/orders")
    assert info.value.status == 200
    _query(info.value)
    expect(page.get_by_role("heading", name="訂單管理")).to_be_visible()


def _search_resp(page: Page, keyword: str | None = None):
    if keyword is not None:
        page.get_by_placeholder("訂單編號或會員 Email").fill(keyword)
    with page.expect_response(_is_list_request) as info:
        page.get_by_role("button", name="搜尋", exact=True).click()
    assert info.value.status == 200
    return info.value


def _search(page: Page, keyword: str | None = None) -> dict:
    return _query(_search_resp(page, keyword))


def _open_detail(page: Page, order_id: str) -> None:
    with page.expect_response(
        lambda r: r.request.method == "GET" and urlparse(r.url).path.endswith(f"/admin/orders/{order_id}")
    ) as info:
        _open(page, f"#/admin/manage/orders/{order_id}")
    assert info.value.status == 200
    # 錨點：頁面上完整的 order_id（不是只等容器可見，否則換單時可能讀到上一張的內容）
    expect(page.get_by_test_id("admin-order-detail")).to_contain_text(order_id)


def _confirm(page: Page) -> None:
    page.locator(".swal2-confirm").click()


def _status(db, order_id: str) -> int:
    return db.execute("SELECT payment_status FROM orders WHERE order_id = %s", (order_id,)).fetchone()[0]


def _btn(page: Page, name: str):
    return page.get_by_test_id("admin-order-detail").get_by_role("button", name=name, exact=True)


def _make_pending(make_order, member, tour, status=-1):
    return make_order(member, tour["tour_id"], payment_status=status)


def _row(page: Page, order_id: str):
    return page.get_by_test_id("admin-order-row").filter(has_text=order_id[:8])


# ---------- 取消、退款 ----------


def test_support_cancels_member_pending_order(page: Page, db, make_user, make_tour, make_order):
    support = make_user(role="support")
    member = make_user()
    order = _make_pending(make_order, member, make_tour(price=1000))
    _login(page, support)
    _open_list(page)
    _search(page, member["email"])
    row = _row(page, order["order_id"])
    expect(row).to_have_count(1)
    expect(row).to_contain_text(member["email"])
    expect(row).to_contain_text("NT$1,000")
    expect(row).to_contain_text("待付款")
    row.get_by_role("link", name=order["order_id"][:8]).click()
    expect(page.get_by_test_id("admin-order-detail")).to_be_visible()
    expect(page.get_by_test_id("admin-order-status")).to_have_text("待付款")
    expect(_btn(page, "退款")).to_have_count(0)

    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/orders/{order['order_id']}/cancel")) as resp:
        _btn(page, "取消訂單").click()
        _confirm(page)
    assert resp.value.status == 200
    assert _status(db, order["order_id"]) == 2
    # 重新載入後才有的結果：狀態變已取消、取消與退款按鈕都消失
    expect(page.get_by_test_id("admin-order-status")).to_have_text("已取消")
    expect(_btn(page, "取消訂單")).to_have_count(0)
    expect(_btn(page, "退款")).to_have_count(0)


def test_support_refunds_paid_order(page: Page, db, make_user, make_tour, make_order):
    support = make_user(role="support")
    order = make_order(make_user(), make_tour(price=1000)["tour_id"], payment_status=1)
    _login(page, support)
    _open_detail(page, order["order_id"])
    expect(page.get_by_test_id("admin-order-status")).to_have_text("已付款")
    expect(_btn(page, "取消訂單")).to_have_count(0)

    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/orders/{order['order_id']}/refund")) as resp:
        _btn(page, "退款").click()
        _confirm(page)
    assert resp.value.status == 200
    assert _status(db, order["order_id"]) == 3
    expect(page.get_by_test_id("admin-order-status")).to_have_text("已退款")
    expect(_btn(page, "退款")).to_have_count(0)


def test_refund_button_hidden_for_unpaid(page: Page, db, make_user, make_tour, make_order):
    support = make_user(role="support")
    member = make_user()
    tour = make_tour(price=1000)
    pending = _make_pending(make_order, member, tour, -1)
    paid = make_order(member, tour["tour_id"], payment_status=1)
    cancelled = make_order(member, tour["tour_id"], payment_status=2)
    overdue = _make_pending(make_order, member, tour, -1)
    db.execute("UPDATE orders SET created_at = now() - interval '61 minutes' WHERE order_id = %s", (overdue["order_id"],))
    busy = _make_pending(make_order, member, tour, 0)
    db.execute(
        "INSERT INTO payment (user_id, order_id, payment_method, payment_status) VALUES (%s, %s, 'credit_card', 0)",
        (member["user_id"], busy["order_id"]),
    )
    try:
        _login(page, support)
        # 對照：待付款有取消、沒有退款；已付款有退款、沒有取消
        _open_detail(page, pending["order_id"])
        expect(_btn(page, "取消訂單")).to_have_count(1)
        expect(_btn(page, "退款")).to_have_count(0)
        _open_detail(page, paid["order_id"])
        expect(_btn(page, "退款")).to_have_count(1)
        expect(_btn(page, "取消訂單")).to_have_count(0)
        # 已取消、已逾時（未寫入）、付款處理中：兩顆都沒有
        for order, label in [(cancelled, "已取消"), (overdue, "已逾時"), (busy, "付款處理中")]:
            _open_detail(page, order["order_id"])
            expect(page.get_by_test_id("admin-order-status")).to_have_text(label)
            expect(_btn(page, "退款")).to_have_count(0)
            expect(_btn(page, "取消訂單")).to_have_count(0)
    finally:
        db.execute("DELETE FROM payment WHERE order_id = %s", (busy["order_id"],))


def _strip_permissions(page: Page, drop: set[str]) -> None:
    """攔 login/status，只拿掉指定權限（真實角色沒有「有 order:read、缺 cancel／refund」的組合）。"""

    def handler(route):
        resp = route.fetch()
        body = resp.json()
        user = body["data"]["user"]
        user["permissions"] = [p for p in user["permissions"] if p not in drop]
        route.fulfill(response=resp, json=body)

    page.route(re.compile(r".*/login/status$"), handler)


@pytest.mark.parametrize(
    "drop,hidden_on,shown_on",
    [("order:cancel", "取消訂單", "退款"), ("order:refund", "退款", "取消訂單")],
)
def test_action_buttons_follow_permissions(page: Page, make_user, make_tour, make_order, drop, hidden_on, shown_on):
    support = make_user(role="support")
    member = make_user()
    tour = make_tour(price=1000)
    pending = _make_pending(make_order, member, tour, -1)
    paid = make_order(member, tour["tour_id"], payment_status=1)
    _strip_permissions(page, {drop})
    _login(page, support)
    # 缺權限的按鈕不顯示；另一顆（對照）在它該出現的狀態仍顯示
    target, other = (pending, paid) if hidden_on == "取消訂單" else (paid, pending)
    _open_detail(page, other["order_id"])
    expect(_btn(page, shown_on)).to_have_count(1)
    _open_detail(page, target["order_id"])
    expect(page.get_by_test_id("admin-order-status")).to_have_text("待付款" if hidden_on == "取消訂單" else "已付款")
    expect(_btn(page, hidden_on)).to_have_count(0)


def test_admin_cancel_overdue_conflict_reloads_status(page: Page, db, make_user, make_tour, make_order):
    support = make_user(role="support")
    order = _make_pending(make_order, make_user(), make_tour(price=1000))
    _login(page, support)
    _open_detail(page, order["order_id"])
    expect(_btn(page, "取消訂單")).to_have_count(1)
    # 頁面載入後才逾時：按鈕還在，後端會回 409 並把狀態寫成 4
    db.execute("UPDATE orders SET created_at = now() - interval '61 minutes' WHERE order_id = %s", (order["order_id"],))
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/orders/{order['order_id']}/cancel")) as resp:
        _btn(page, "取消訂單").click()
        _confirm(page)
    assert resp.value.status == 409
    assert _status(db, order["order_id"]) == 4
    expect(page.locator(".swal2-popup")).to_contain_text("訂單已逾時")
    _confirm(page)
    # 重新載入後的狀態，而不只是 alert
    expect(page.get_by_test_id("admin-order-status")).to_have_text("已逾時")
    expect(_btn(page, "取消訂單")).to_have_count(0)


def test_refunded_coupon_order_detail_renders(page: Page, db, make_user, make_tour, make_order, make_coupon):
    """spec §13 第 11 點：已退款的券單 discount.coupon 為 null、money.discount_type 仍是 coupon。"""
    support = make_user(role="support")
    member = make_user()
    coupon = make_coupon(member, discount=100)
    order = make_order(member, make_tour(price=1000)["tour_id"], payment_status=1)
    db.execute(
        "UPDATE user_coupon SET status = 1, order_id = %s WHERE coupon_id = %s", (order["order_id"], coupon["coupon_id"])
    )
    db.execute("UPDATE orders SET discount_type = 'coupon' WHERE order_id = %s", (order["order_id"],))
    db.execute(
        "INSERT INTO payment (user_id, order_id, payment_method, payment_status, discount_price) "
        "VALUES (%s, %s, 'credit_card', 1, 900)",
        (member["user_id"], order["order_id"]),
    )
    try:
        _login(page, support)
        _open_detail(page, order["order_id"])
        expect(page.get_by_test_id("admin-order-coupon")).to_contain_text(coupon["code"])
        with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/refund")) as resp:
            _btn(page, "退款").click()
            _confirm(page)
        assert resp.value.status == 200
        expect(page.get_by_test_id("admin-order-status")).to_have_text("已退款")
        detail = page.get_by_test_id("admin-order-detail")
        # 券已釋放：券欄位是占位；折扣金額與類型以 money 為準
        expect(page.get_by_test_id("admin-order-coupon")).to_have_text("—")
        expect(page.get_by_test_id("admin-order-discount")).to_contain_text("優惠券")
        expect(page.get_by_test_id("admin-order-discount")).to_contain_text("-NT$100")
        expect(detail).to_contain_text("NT$900")
        expect(detail).not_to_contain_text("coupon")
        expect(page.locator(".swal2-popup.swal2-icon-error")).to_have_count(0)
    finally:
        db.execute("DELETE FROM payment WHERE order_id = %s", (order["order_id"],))


# ---------- 列表 ----------


def test_admin_orders_filter_and_paging(page: Page, db, make_user, make_tour, make_order):
    support = make_user(role="support")
    member = make_user()
    tour = make_tour(price=1000)
    orders = [make_order(member, tour["tour_id"], payment_status=-1) for _ in range(21)]
    make_order(make_user(), tour["tour_id"], payment_status=-1)  # 其他會員的單：清空 keyword 後 total 要比 21 多
    db.execute("UPDATE orders SET payment_status = 1 WHERE order_id = %s", (orders[0]["order_id"],))
    db.execute("UPDATE orders SET payment_status = 2 WHERE order_id = %s", (orders[1]["order_id"],))
    for i, o in enumerate(orders):  # orders[0] 最新；orders[20] 是 10 天前
        interval = f"make_interval(mins => {i})" if i < 20 else "interval '10 days'"
        db.execute(f"UPDATE orders SET created_at = {TODAY_NOON} - {interval} WHERE order_id = %s", (o["order_id"],))
    today = str(db.execute("SELECT (now() AT TIME ZONE 'Asia/Taipei')::date").fetchone()[0])
    yesterday = str(db.execute("SELECT (now() AT TIME ZONE 'Asia/Taipei')::date - 1").fetchone()[0])

    _login(page, support)
    _open_list(page)
    q = _search(page, member["email"])
    assert q["keyword"] == [member["email"]] and q["limit"] == ["20"]
    rows = page.get_by_test_id("admin-order-row")
    expect(page.get_by_text("共 21 筆")).to_be_visible()
    expect(rows).to_have_count(20)
    expect(rows.first).to_contain_text(orders[0]["order_id"][:8])
    expect(_row(page, orders[20]["order_id"])).to_have_count(0)

    # 分頁
    with page.expect_response(_is_list_request) as info:
        page.get_by_role("button", name="下一頁").click()
    assert _query(info.value)["page"] == ["2"]
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text(orders[20]["order_id"][:8])
    expect(page.get_by_role("button", name="下一頁")).to_be_disabled()
    page.get_by_role("button", name="上一頁").click()
    expect(rows).to_have_count(20)

    # 狀態多選：逗號相連一個參數
    page.get_by_role("checkbox", name="已付款").check()
    q = _search(page)
    assert q["payment_status"] == ["1"]
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text(orders[0]["order_id"][:8])
    page.get_by_role("checkbox", name="已取消").check()
    q = _search(page)
    assert sorted(q["payment_status"][0].split(",")) == ["1", "2"]
    expect(rows).to_have_count(2)
    # 待付款對應 -1 與 0
    page.get_by_role("checkbox", name="已付款").uncheck()
    page.get_by_role("checkbox", name="已取消").uncheck()
    page.get_by_role("checkbox", name="待付款").check()
    q = _search(page)
    assert sorted(q["payment_status"][0].split(",")) == ["-1", "0"]
    expect(page.get_by_text("共 19 筆")).to_be_visible()

    # 清空狀態：不送 payment_status；請求是 200（空字串會 400），列表回到 21 筆
    page.get_by_role("checkbox", name="待付款").uncheck()
    q = _search(page)
    assert "payment_status" not in q
    expect(page.get_by_text("共 21 筆")).to_be_visible()

    # 日期區間（Asia/Taipei 日曆日）
    page.get_by_label("建立日期起").fill(today)
    q = _search(page)
    assert q["date_from"] == [today] and "date_to" not in q
    expect(page.get_by_text("共 20 筆")).to_be_visible()
    page.get_by_label("建立日期起").fill("")
    page.get_by_label("建立日期迄").fill(yesterday)
    q = _search(page)
    assert q["date_to"] == [yesterday] and "date_from" not in q
    expect(page.get_by_text("共 1 筆")).to_be_visible()
    expect(rows.first).to_contain_text(orders[20]["order_id"][:8])
    # 清空日期：不送空字串，列表恢復
    page.get_by_label("建立日期迄").fill("")
    q = _search(page)
    assert "date_from" not in q and "date_to" not in q
    expect(page.get_by_text("共 21 筆")).to_be_visible()

    # 清空 keyword：不送 keyword；回應 total 等於 DB 全體列表總數（比 email 篩選的 21 筆多），畫面同步更新
    resp = _search_resp(page, "")
    assert "keyword" not in _query(resp)
    total = resp.json()["data"]["total"]
    db_total = db.execute('SELECT count(*) FROM orders o JOIN "user" u ON u.user_id = o.user_id').fetchone()[0]
    assert total > 21
    assert total == db_total
    expect(page.get_by_text(f"共 {total} 筆")).to_be_visible()
    expect(page.get_by_text("共 21 筆")).to_have_count(0)
    expect(page.locator(".swal2-popup")).to_have_count(0)


def test_first_item_removed_shows_placeholder(page: Page, db, make_user, make_tour, make_order):
    support = make_user(role="support")
    member = make_user()
    order = make_order(member, make_tour(price=1000)["tour_id"], payment_status=1)
    db.execute("DELETE FROM order_item WHERE order_item_id = %s", (order["order_item_id"],))
    _login(page, support)
    _open_list(page)
    _search(page, member["email"])
    row = _row(page, order["order_id"])
    expect(row).to_have_count(1)
    expect(row).to_contain_text("（行程已移除）")
    # 詳情也不是空白頁
    _open_detail(page, order["order_id"])
    expect(page.get_by_test_id("admin-order-status")).to_have_text("已付款")


def test_list_shows_overdue_label(page: Page, db, make_user, make_tour, make_order):
    support = make_user(role="support")
    member = make_user()
    tour = make_tour(price=1000)
    pending = _make_pending(make_order, member, tour)
    overdue = _make_pending(make_order, member, tour)
    db.execute("UPDATE orders SET created_at = now() - interval '61 minutes' WHERE order_id = %s", (overdue["order_id"],))
    _login(page, support)
    _open_list(page)
    _search(page, member["email"])
    expect(page.get_by_test_id("admin-order-row")).to_have_count(2)
    expect(_row(page, overdue["order_id"])).to_contain_text("已逾時")
    expect(_row(page, pending["order_id"])).to_contain_text("待付款")
    expect(_row(page, pending["order_id"])).not_to_contain_text("已逾時")
    assert _status(db, overdue["order_id"]) == -1  # 讀取不寫入


def test_admin_orders_api_401_redirects_to_login(page: Page, db, make_user):
    support = make_user(role="support")
    _login(page, support)
    _open_list(page)
    db.execute('UPDATE "user" SET password = %s WHERE user_id = %s', (OTHER_PASSWORD_HASH, support["user_id"]))
    with page.expect_response(lambda r: _is_list_request(r) and r.status == 401):
        page.get_by_role("button", name="搜尋", exact=True).click()
    page.wait_for_url("**/#/admin/login", timeout=10_000)
    assert page.evaluate("localStorage.getItem('authToken')") is None


def test_list_failure_keeps_applied_state_consistent(page: Page, db, make_user, make_tour, make_order):
    """起日晚於迄日 → 400：畫面上的結果、頁碼與已套用的篩選維持上一次成功的狀態，之後翻頁不會一直 400。"""
    support = make_user(role="support")
    member = make_user()
    tour = make_tour(price=1000)
    orders = [make_order(member, tour["tour_id"], payment_status=-1) for _ in range(21)]
    for i, o in enumerate(orders):  # 讓第 2 頁固定是 orders[20]
        db.execute(f"UPDATE orders SET created_at = {TODAY_NOON} - make_interval(mins => {i}) WHERE order_id = %s", (o["order_id"],))
    _login(page, support)
    _open_list(page)
    _search(page, member["email"])
    rows = page.get_by_test_id("admin-order-row")
    with page.expect_response(_is_list_request) as info:
        page.get_by_role("button", name="下一頁").click()
    assert _query(info.value)["page"] == ["2"]
    expect(page.get_by_text("第 2 / 2 頁，共 21 筆")).to_be_visible()
    expect(rows).to_have_count(1)

    # 起日晚於迄日：後端 400
    page.get_by_label("建立日期起").fill("2030-01-02")
    page.get_by_label("建立日期迄").fill("2030-01-01")
    with page.expect_response(_is_list_request) as bad:
        page.get_by_role("button", name="搜尋", exact=True).click()
    assert bad.value.status == 400
    expect(page.locator(".swal2-popup")).to_be_visible()
    page.locator(".swal2-confirm").click()
    # 結果與頁碼仍一致：還是第 2 頁那一筆，沒有被改成第 1 頁或空列表
    expect(page.get_by_text("第 2 / 2 頁，共 21 筆")).to_be_visible()
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text(orders[20]["order_id"][:8])

    # 翻頁沿用上一次成功的篩選（email、不含壞日期），不會一直 400
    with page.expect_response(_is_list_request) as info:
        page.get_by_role("button", name="上一頁").click()
    assert info.value.status == 200
    q = _query(info.value)
    assert q["keyword"] == [member["email"]] and q["page"] == ["1"]
    assert "date_from" not in q and "date_to" not in q
    expect(page.get_by_text("第 1 / 2 頁，共 21 筆")).to_be_visible()
    expect(rows).to_have_count(20)


@pytest.mark.parametrize("kind,expected", [("not-a-uuid", 400), ("random-uuid", 404)])
def test_order_detail_not_found_shows_inline_message_only(page: Page, make_user, kind, expected):
    """網址 order_id 非 UUID（400）或查無此單（404）：只顯示行內訊息，不跳錯誤框。
    每個案例各自全新頁面載入，且等到對應狀態碼的回應後才斷言。"""
    order_id = "not-a-uuid" if kind == "not-a-uuid" else str(uuid.uuid4())
    _login(page, make_user(role="support"))
    with page.expect_response(lambda r: f"/admin/orders/{order_id}" in r.url and r.status == expected):
        _open(page, f"#/admin/manage/orders/{order_id}")
    expect(page.get_by_text("查無此訂單")).to_be_visible()
    expect(page.locator(".swal2-popup")).to_have_count(0)
    expect(page.get_by_test_id("admin-order-detail")).to_have_count(0)


def test_admin_cancel_already_cancelled_conflict_reloads_status(page: Page, db, make_user, make_tour, make_order):
    support = make_user(role="support")
    order = _make_pending(make_order, make_user(), make_tour(price=1000))
    _login(page, support)
    _open_detail(page, order["order_id"])
    expect(_btn(page, "取消訂單")).to_have_count(1)
    # 頁面載入後，別處已把它取消：按鈕還在，後端回 409「只有待付款的訂單可以取消」
    db.execute("UPDATE orders SET payment_status = 2 WHERE order_id = %s", (order["order_id"],))
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/orders/{order['order_id']}/cancel")) as resp:
        _btn(page, "取消訂單").click()
        _confirm(page)
    assert resp.value.status == 409
    expect(page.locator(".swal2-popup")).to_contain_text("只有待付款的訂單可以取消")
    _confirm(page)
    expect(page.get_by_test_id("admin-order-status")).to_have_text("已取消")
    expect(_btn(page, "取消訂單")).to_have_count(0)
    expect(_btn(page, "退款")).to_have_count(0)


def test_admin_refund_already_refunded_conflict_reloads_status(page: Page, db, make_user, make_tour, make_order):
    """退款 409：後端只要求 payment_status = 1；載入後被改成 3（已退款）就回 409。"""
    support = make_user(role="support")
    order = make_order(make_user(), make_tour(price=1000)["tour_id"], payment_status=1)
    _login(page, support)
    _open_detail(page, order["order_id"])
    expect(_btn(page, "退款")).to_have_count(1)
    db.execute("UPDATE orders SET payment_status = 3 WHERE order_id = %s", (order["order_id"],))
    with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/orders/{order['order_id']}/refund")) as resp:
        _btn(page, "退款").click()
        _confirm(page)
    assert resp.value.status == 409
    expect(page.locator(".swal2-popup")).to_contain_text("只有已付款的訂單可以退款")
    _confirm(page)
    expect(page.get_by_test_id("admin-order-status")).to_have_text("已退款")
    expect(_btn(page, "退款")).to_have_count(0)
