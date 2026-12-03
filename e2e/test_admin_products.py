"""後台商品頁與 P6a 主線 E2E（P6a Task 18）。

寫入一律只對 make_user 建立的帳號（GC9）；UI 建立的行程標題以 p3- 開頭，測試結束以 delete_tour 清除（GC20）。
上傳檔精準清除：POST /add 寫入 products/<清理後的商品名>/，換圖寫入 products/images/<ISO>-<序號>-<原檔名>；
前者以清理後的名稱（p3_ 前綴斷言）rm -rf 這一個目錄，後者以測試專屬檔名後綴比對後逐檔刪除，不用 glob。
斷言「不存在」前先等載入完成才會出現的錨點；篩選清空後要斷言該次請求是 200 且不帶空字串參數。
"""

import contextlib
import datetime
import json
import os
import re
import subprocess
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from playwright.sync_api import Page, expect

from e2e.conftest import (
    API_BASE,
    FRONTEND_BASE,
    ROOT,
    UPLOAD_ROOT_IN_CONTAINER,
    auth_header,
    delete_tour,
    delete_user,
    insert,
    login_token,
    remove_uploaded_file,
    uploaded_files,
)

TOUR_PNG = Path(__file__).parent / "fixtures" / "tour.png"
MOCK_BASE = os.getenv("TEST_MOCK_NEWEBPAY_BASE", "http://localhost:8095")
ADMIN_PRODUCT = f"{API_BASE}/api/v1/admin/product"
IMAGE_FIELDS = [
    "product_cover_image",
    *[f"product_img{i}" for i in range(1, 7)],
    *[f"feature_img{i}" for i in range(1, 4)],
]
KNOWN_LIST_PARAMS = {"page", "limit", "status", "keyword", "create_date"}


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


def _tag() -> str:
    return uuid.uuid4().hex[:8]


# ---------- 上傳檔清理 ----------


def _product_dir_name(title: str) -> str:
    return re.sub(r"[^a-zA-Z0-9一-龥]", "_", title)


def _remove_product_upload_dir(title: str) -> None:
    """POST /add 寫入 products/<清理後的商品名>/（firebaseUpload.js 的規則）；精準刪掉這一個目錄。"""
    path = UPLOAD_ROOT_IN_CONTAINER + "products/" + _product_dir_name(title)
    assert path.startswith(UPLOAD_ROOT_IN_CONTAINER + "products/p3_"), path
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", "backend", "rm", "-rf", "--", path],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr


def _remove_tagged_images(tag: str) -> None:
    """products/images 下檔名以 -<tag>.png 結尾的檔案（本測試專屬的上傳檔名）逐檔刪除。"""
    prefix = UPLOAD_ROOT_IN_CONTAINER + "products/images/"
    for path in uploaded_files():
        if path.startswith(prefix) and path.endswith(f"-{tag}.png"):
            remove_uploaded_file("/uploads/" + path[len(UPLOAD_ROOT_IN_CONTAINER):])
    left = [p for p in uploaded_files() if p.endswith(f"-{tag}.png")]
    assert left == [], left


@pytest.fixture
def upload_tag():
    """測試專屬的上傳檔名標記；不論測試成敗，結束時都刪除該標記的上傳檔。"""
    tag = f"p3-{_tag()}"
    yield tag
    _remove_tagged_images(tag)


def _png(tag: str) -> dict:
    return {"name": f"{tag}.png", "mimeType": "image/png", "buffer": TOUR_PNG.read_bytes()}


# ---------- 列表頁 helper ----------


def _is_list_request(r) -> bool:
    return r.request.method == "GET" and urlparse(r.url).path.endswith("/admin/product")


def _query(response) -> dict:
    q = parse_qs(urlparse(response.url).query, keep_blank_values=True)
    assert set(q) <= KNOWN_LIST_PARAMS, f"unknown query keys: {set(q) - KNOWN_LIST_PARAMS}"
    assert q["limit"] == ["20"]  # limit 一律要送
    return q


def _open_list(page: Page) -> None:
    with page.expect_response(_is_list_request) as info:
        _open(page, "#/admin/manage/products")
    assert info.value.status == 200
    _query(info.value)
    expect(page.get_by_role("heading", name="商品管理")).to_be_visible()


def _search_resp(page: Page, keyword: str | None = None):
    if keyword is not None:
        page.get_by_placeholder("標題或描述關鍵字").fill(keyword)
    with page.expect_response(_is_list_request) as info:
        page.get_by_role("button", name="搜尋", exact=True).click()
    assert info.value.status == 200
    return info.value


def _search(page: Page, keyword: str | None = None) -> dict:
    return _query(_search_resp(page, keyword))


def _row(page: Page, title: str):
    return page.get_by_test_id("admin-product-row").filter(has_text=title)


def _status_of(db, tour_id: str) -> int:
    return db.execute("SELECT status FROM tour WHERE tour_id = %s", (tour_id,)).fetchone()[0]


def _tour_id_by_title(db, title: str) -> str | None:
    row = db.execute("SELECT tour_id FROM tour WHERE title = %s", (title,)).fetchone()
    return str(row[0]) if row else None


def _is_product_request(method: str, suffix: str):
    return lambda r: r.request.method == method and urlparse(r.url).path.endswith(suffix)


def _confirm(page: Page) -> None:
    page.locator(".swal2-confirm").click()


# ---------- 主線 ----------


def _fill_product_form(page: Page, title: str, start: datetime.date, end: datetime.date, item: str = "travel") -> None:
    """新增表單的共用欄位與十個圖片欄位；子表單（行程／餐廳／飯店）依 item 另填。"""
    if item != "travel":  # 旅遊團只能選行程；其他小分類屬於自助旅行
        page.get_by_label("大分類", exact=True).select_option(value="backpacker")
        page.get_by_label("小分類", exact=True).select_option(value=item)
    page.get_by_label("商品名稱", exact=True).fill(title)
    page.get_by_label("標語", exact=True).fill("p3 標語")
    page.get_by_label("價格", exact=True).fill("1500")
    page.get_by_label("天數", exact=True).fill("3")
    page.get_by_label("國家", exact=True).fill("日本")
    page.get_by_label("地區", exact=True).fill("東京")
    page.get_by_label("地址", exact=True).fill("東京都測試 1-1")
    page.get_by_label("地圖連結", exact=True).fill("https://maps.example.com/p3")
    page.get_by_label("行事曆連結", exact=True).fill("https://calendar.example.com/p3")
    page.get_by_label("偏好一", exact=True).fill("1")
    page.get_by_label("偏好二", exact=True).fill("2")
    page.get_by_label("偏好三", exact=True).fill("3")
    page.get_by_label("商品描述", exact=True).fill("p3 商品描述")
    page.get_by_label("開始日期", exact=True).fill(start.isoformat())
    page.get_by_label("結束日期", exact=True).fill(end.isoformat())
    page.get_by_label("上下架狀態", exact=True).select_option(label="上架")
    for i, name in enumerate(["一", "二", "三", "四", "五", "六"], start=1):
        page.get_by_label(f"圖片{name}說明", exact=True).fill(f"說明{i}")
    if item == "travel":
        for i, name in enumerate(["一", "二", "三"], start=1):
            page.get_by_label(f"特色說明{name}", exact=True).fill(f"特色{i}")
        page.get_by_label("行程簡介", exact=True).fill("p3 行程簡介")
    for field in IMAGE_FIELDS:
        page.get_by_test_id(f"file-{field}").set_input_files(str(TOUR_PNG))


def _pay_in_new_context(browser, member: dict, title: str, tour_id: str) -> str:
    """會員（新 context）：搜尋看得到 → 詳情加入購物車 → 結帳 → mock 付款成功；回傳 order_id。"""
    ctx = browser.new_context()
    try:
        ctx.set_default_timeout(15_000)
        page = ctx.new_page()
        _login(page, member)
        _open(page, f"#/search?keyword={title}")
        cards = page.get_by_test_id("tour-card")
        expect(cards).to_have_count(1)  # 載入完成後才會出現的錨點；也代表標題搜尋命中且只有一筆
        expect(cards.first).to_contain_text(title)
        _open(page, f"#/tour/{tour_id}")
        expect(page.get_by_role("heading", name=title)).to_be_visible()
        page.get_by_label("人數").fill("1")
        page.get_by_role("button", name="加入購物車").click()
        expect(page.get_by_text("已加入購物車")).to_be_visible()
        _open(page, "#/cart")
        expect(page.get_by_test_id("cart-item")).to_have_count(1)
        page.get_by_role("button", name="去結帳").click()
        page.wait_for_url(re.compile(r".*#/pay\?order=.+"))
        order_id = page.url.split("order=")[1]
        expect(page.get_by_label("email")).not_to_have_value("")
        page.get_by_label("全名").fill("測試用戶")
        page.get_by_label("地址").fill("台北市測試路1號")
        page.get_by_label("連絡電話").fill("0912345678")
        page.get_by_role("button", name="確認並前往付款").click()
        page.wait_for_url(f"{MOCK_BASE}/**")
        page.get_by_role("button", name="付款成功").click()
        page.wait_for_url("**/#/pay/result?order=*")
        expect(page.get_by_text("付款成功")).to_be_visible(timeout=15_000)
        return order_id
    finally:
        ctx.close()


def _refund_in_new_context(browser, support: dict, member: dict, order_id: str) -> None:
    ctx = browser.new_context()
    try:
        ctx.set_default_timeout(15_000)
        page = ctx.new_page()
        _login(page, support)
        with page.expect_response(
            lambda r: r.request.method == "GET" and urlparse(r.url).path.endswith("/admin/orders") and r.status == 200
        ):
            _open(page, "#/admin/manage/orders")
        page.get_by_placeholder("訂單編號或會員 Email").fill(member["email"])
        with page.expect_response(
            lambda r: r.request.method == "GET" and urlparse(r.url).path.endswith("/admin/orders") and r.status == 200
        ):
            page.get_by_role("button", name="搜尋", exact=True).click()
        rows = page.get_by_test_id("admin-order-row")
        expect(rows).to_have_count(1)
        expect(rows.first).to_contain_text(order_id[:8])
        expect(rows.first).to_contain_text("已付款")
        rows.first.get_by_role("link", name=order_id[:8]).click()
        detail = page.get_by_test_id("admin-order-detail")
        expect(detail).to_contain_text(order_id)
        expect(page.get_by_test_id("admin-order-status")).to_have_text("已付款")
        with page.expect_response(
            lambda r: r.request.method == "POST" and r.url.endswith(f"/orders/{order_id}/refund")
        ) as resp:
            detail.get_by_role("button", name="退款", exact=True).click()
            _confirm(page)
        assert resp.value.status == 200
        expect(page.get_by_test_id("admin-order-status")).to_have_text("已退款")
    finally:
        ctx.close()


def _member_sees_refunded(browser, member: dict, order_id: str) -> None:
    ctx = browser.new_context()
    try:
        ctx.set_default_timeout(15_000)
        page = ctx.new_page()
        _login(page, member)
        _open(page, "#/admin/userprofile?tab=orders")
        rows = page.get_by_test_id("order-row")
        expect(rows).to_have_count(1)
        expect(rows.first).to_contain_text(order_id[:8])
        expect(rows.first).to_contain_text("已退款")
    finally:
        ctx.close()


def test_p6a_main_flow(page: Page, browser, db, make_user):
    """spec §0：product_manager 新增行程 → 前台搜尋 → 會員結帳付款 → support 搜尋訂單並退款 → 會員看到已退款。"""
    title = f"p3-{_tag()}-main"
    pm = make_user(role="product_manager")
    member = make_user()
    support = make_user(role="support")
    today = datetime.date.today()
    start, end = today + datetime.timedelta(days=10), today + datetime.timedelta(days=12)
    tour_id = None
    try:
        _login(page, pm)
        _open_list(page)
        page.get_by_role("link", name="新增行程", exact=True).click()
        page.wait_for_url(re.compile(r".*#/admin/manage/products/new$"))
        expect(page.get_by_test_id("admin-product-form")).to_be_visible()
        _fill_product_form(page, title, start, end)
        # 儲存成功會導回列表，onMounted 會再送一次列表請求；先等到它，後面的搜尋才不會和它搶
        with (
            page.expect_response(_is_list_request) as relist,
            page.expect_response(_is_product_request("POST", "/admin/product/add")) as resp,
        ):
            page.get_by_role("button", name="儲存", exact=True).click()
        assert resp.value.status == 201, resp.value.text()
        assert relist.value.status == 200
        tour_id = _tour_id_by_title(db, title)
        assert tour_id is not None
        # 封面圖路徑含推算出的上傳目錄：teardown 刪的就是這個目錄，證明路徑真的命中
        cover = db.execute("SELECT cover_image FROM tour WHERE tour_id = %s", (tour_id,)).fetchone()[0]
        assert "/products/" + _product_dir_name(title) + "/" in cover, cover
        row = db.execute(
            "SELECT status, price, type, item, tour_start_date::date, tour_end_date::date FROM tour WHERE tour_id = %s",
            (tour_id,),
        ).fetchone()
        assert row == (1, 1500, "tourgroup", "travel", start, end)

        # 回到列表：以標題搜尋，看到上架、價錢
        expect(page).to_have_url(re.compile(r".*#/admin/manage/products$"))
        q = _search(page, title)
        assert q["keyword"] == [title]  # 搜尋真的帶了標題（不帶 keyword 時列表只會多出其他商品）
        row_el = _row(page, title)
        expect(row_el).to_have_count(1)
        expect(row_el).to_contain_text("上架")
        expect(row_el).to_contain_text("NT$1,500")

        order_id = _pay_in_new_context(browser, member, title, tour_id)
        _refund_in_new_context(browser, support, member, order_id)
        _member_sees_refunded(browser, member, order_id)
        assert db.execute("SELECT payment_status FROM orders WHERE order_id = %s", (order_id,)).fetchone()[0] == 3
    finally:
        # 巢狀 try/finally：前面任何一步丟例外，上傳目錄仍一定會被清
        try:
            tour_id = tour_id or _tour_id_by_title(db, title)
            try:
                delete_user(db, member["user_id"])
            finally:
                if tour_id:
                    delete_tour(db, tour_id)
        finally:
            _remove_product_upload_dir(title)


# ---------- 編輯 ----------


def _open_edit(page: Page, tour_id: str, title: str) -> None:
    with page.expect_response(_is_product_request("GET", f"/admin/product/{tour_id}")) as info:
        _open(page, f"#/admin/manage/products/{tour_id}/edit")
    assert info.value.status == 200
    # 錨點：回填完成後欄位值才會是這個標題
    expect(page.get_by_label("商品名稱", exact=True)).to_have_value(title)


def test_edit_product_keeps_status_and_replaces_image(page: Page, db, make_user, make_tour, upload_tag):
    pm = make_user(role="product_manager")
    tour = make_tour(status=2)  # 下架：才看得出編輯沒有動到狀態
    original_cover = db.execute("SELECT cover_image FROM tour WHERE tour_id = %s", (tour["tour_id"],)).fetchone()[0]
    _login(page, pm)
    _open_edit(page, tour["tour_id"], tour["title"])
    page.get_by_label("標語", exact=True).fill("換圖後的標語")
    page.get_by_test_id("file-product_cover_image").set_input_files(_png(upload_tag))
    with (
        page.expect_response(_is_product_request("POST", "/admin/product/images")) as up,
        page.expect_response(_is_product_request("PATCH", f"/admin/product/{tour['tour_id']}")) as patch,
    ):
        page.get_by_role("button", name="儲存", exact=True).click()
    assert up.value.status == 201
    assert patch.value.status == 200
    new_url = up.value.json()["data"][0]["url"]
    assert new_url.endswith(f"-{upload_tag}.png")
    body = patch.value.request.post_data_json
    assert body["product_cover_image"] == new_url  # PATCH 帶的是上傳回應的網址
    assert not {"product_status", "status"} & set(body)  # 編輯不送狀態
    row = db.execute("SELECT status, cover_image, slogan FROM tour WHERE tour_id = %s", (tour["tour_id"],)).fetchone()
    assert row == (2, new_url, "換圖後的標語")
    assert row[1] != original_cover


def _detail(user: dict, tour_id: str) -> dict:
    r = requests.get(f"{ADMIN_PRODUCT}/{tour_id}", headers=auth_header(user), timeout=10)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _strip_volatile(d: dict) -> dict:
    """同 tests/test_admin_products.py::_strip_volatile：不比 tour_product.updated_at 與 restaurant_menu_id，菜單依序比 name／price／description。"""
    d = json.loads(json.dumps(d))
    d["tour_product"].pop("updated_at", None)
    if d.get("food"):
        d["food"]["menu"] = [{k: m[k] for k in ("name", "price", "description")} for m in d["food"]["menu"]]
    return d


def _make_round_trip_tour(db, make_tour, item: str, seed_shape: bool = False, with_detail: bool = True) -> dict:
    """依 tests/test_admin_products.py::_food_tour／_hotel_tour 的資料形狀建立 status = 2 的行程（以 dbfactory.insert）。

    seed_shape：模擬 db/seed/R__seed.sql 的 food／hotel 行程，同時有 tour_detail 列（make_tour 不允許，這裡自己 insert）。
    with_detail=False（只對 travel／spot 有意義）：行程沒有 tour_detail 列（seed 沒有這種形狀，seed 的 travel／spot 都有）。
    travel／spot 的 tour_end_date 用非午夜（23:59:59），讓日期對照真的會被截斷時轉紅。
    """
    if item in ("travel", "spot"):
        end = datetime.datetime(2031, 6, 30, 23, 59, 59, tzinfo=datetime.timezone.utc)
        start = datetime.datetime(2031, 6, 28, 8, 30, 0, tzinfo=datetime.timezone.utc)
        return make_tour(item=item, status=2, start_date=start, end_date=end, with_detail=with_detail)
    if item == "food":
        tour = make_tour(item="food", status=2, with_detail=False)
        rest = insert(db, "restaurant", tour_id=tour["tour_id"])
        for week, hours in [("Monday", "11:00~14:00"), ("Monday", "17:00~21:00"), ("Friday", "17:00~00:00")]:
            insert(db, "restaurant_business", restaurant_id=rest["restaurant_id"], week=week, business_hours=hours)
        for i in range(3):
            insert(db, "restaurant_menu", restaurant_id=rest["restaurant_id"], name=f"p3菜{i}", price=50 + i, description=f"菜說明{i}")
    elif item == "hotel":
        tour = make_tour(item="hotel", status=2, with_detail=False)
        hotel = insert(db, "hotel", tour_id=tour["tour_id"], facility_desc="設施", food_desc="餐飲", room_desc="客房",
                       leisure_desc="休閒", traffic_desc="交通", other_desc="其他")  # fmt: skip
        tag = _tag()
        for i in range(2):
            insert(db, "hotel_room", hotel_id=hotel["hotel_id"], title=f"p3房{i}-{tag}", capacity=2 + i, room_count=5 + i)
    if seed_shape:
        insert(db, "tour_detail", tour_id=tour["tour_id"])
    return tour


@pytest.mark.parametrize(
    ("item", "seed_shape", "with_detail"),
    [
        ("food", False, True),
        ("hotel", False, True),
        ("food", True, True),
        ("hotel", True, True),
        ("travel", False, True),
        ("spot", False, True),
        ("travel", False, False),
    ],
    ids=["food", "hotel", "food-seed-shape", "hotel-seed-shape", "travel", "spot", "travel-no-detail"],
)
def test_edit_without_changes_keeps_detail(page: Page, db, make_user, make_tour, item, seed_shape, with_detail):
    """spec §13 第 3 點：開編輯頁、不改任何欄位直接儲存，前後兩次詳情 GET 相同、status 不變（food 含 3 筆菜單）。

    seed-shape：food／hotel 同時有 tour_detail 列（seed 的 7 筆就是這個形狀），編輯不可送出非對應的子資料。
    travel-no-detail：travel 行程沒有 tour_detail 列（seed 沒有這種形狀）：不可送 product_detail（後端會 404），也不顯示行程內容區塊。
    """
    pm = make_user(role="product_manager")
    tour = _make_round_trip_tour(db, make_tour, item, seed_shape, with_detail)
    before = _detail(pm, tour["tour_id"])
    if item == "food":
        assert [m["description"] for m in before["food"]["menu"]] == ["菜說明0", "菜說明1", "菜說明2"]
    _login(page, pm)
    _open_edit(page, tour["tour_id"], tour["title"])
    # 子表單回填完成的錨點
    if item == "food":
        expect(page.get_by_test_id("admin-menu-item")).to_have_count(3)
    elif item == "hotel":
        expect(page.get_by_test_id("admin-room-item")).to_have_count(2)
    elif with_detail:
        expect(page.get_by_label("行程簡介", exact=True)).to_have_value(before["travel"]["itinerary"])
    else:
        assert before.get("travel") is None  # 形狀確認：沒有 tour_detail 就沒有 travel 區塊
        expect(page.get_by_test_id("admin-product-form")).to_be_visible()
        expect(page.get_by_label("商品名稱", exact=True)).to_have_value(tour["title"])
    # 顯示也依小分類且詳情要有該區塊：food／hotel（含 seed 形狀）與沒有 tour_detail 的 travel 沒有行程內容區塊與特色圖片欄，其餘 travel／spot 有
    has_detail_ui = 1 if item in ("travel", "spot") and with_detail else 0
    expect(page.get_by_test_id("admin-product-detail")).to_have_count(has_detail_ui)
    expect(page.get_by_test_id("file-feature_img1")).to_have_count(has_detail_ui)
    expect(page.get_by_test_id("file-product_cover_image")).to_have_count(1)  # 對照：一般圖片欄一直都在
    if seed_shape:
        # 後端對有 tour_detail 的行程一律回 travel 區塊（形狀確認）；前端不可因此送 product_detail
        assert before.get("travel") is not None
    with page.expect_response(_is_product_request("PATCH", f"/admin/product/{tour['tour_id']}")) as patch:
        page.get_by_role("button", name="儲存", exact=True).click()
    assert patch.value.status == 200, patch.value.text()
    sent = patch.value.request.post_data_json
    expected_child = {"travel": "product_detail", "spot": "product_detail", "food": "product_restaurant", "hotel": "product_hotel"}[item]
    expected_keys = {expected_child} if with_detail else set()
    assert {"product_detail", "product_restaurant", "product_hotel"} & set(sent) == expected_keys
    assert _strip_volatile(_detail(pm, tour["tour_id"])) == _strip_volatile(before)
    assert _status_of(db, tour["tour_id"]) == 2


def test_edit_form_shows_backend_400_message(page: Page, make_user, make_tour):
    """前端不吞後端的 400：travel 天數 0 被後端擋下，錯誤框顯示的就是回應的 message。"""
    pm = make_user(role="product_manager")
    tour = make_tour()
    _login(page, pm)
    _open_edit(page, tour["tour_id"], tour["title"])
    page.get_by_label("天數", exact=True).fill("0")
    with page.expect_response(_is_product_request("PATCH", f"/admin/product/{tour['tour_id']}")) as patch:
        page.get_by_role("button", name="儲存", exact=True).click()
    assert patch.value.status == 400
    message = patch.value.json()["message"]
    assert "天數" in message
    expect(page.locator(".swal2-popup")).to_contain_text(message)


# ---------- 新增 food／hotel、新增表單的錯誤與分類 ----------


def _capture_add_body(page: Page) -> dict:
    """攔 POST /add 把原始 body 記下來再放行（response.request 對 multipart 取不到 body，route 的 request 取得到）。"""
    captured: dict = {}

    def handler(route):
        captured["body"] = route.request.post_data_buffer
        route.continue_()

    page.route(re.compile(r".*/admin/product/add$"), handler)
    return captured


def _multipart_field(body: bytes, name: str) -> str:
    """從 multipart body 取出某個文字欄位的值（檔案是二進位，decode 時略過壞位元組即可）。"""
    assert body, "沒有攔到 /add 的 body"
    raw = body.decode("utf-8", errors="replace")
    m = re.search(rf'name="{re.escape(name)}"\r\n\r\n(.*?)\r\n--', raw, re.S)
    assert m, f"multipart 沒有欄位 {name}"
    return m.group(1)


def _fill_food_section(page: Page, hours: str = "11:00~14:00") -> None:
    page.get_by_label("每日預約上限", exact=True).fill("30")
    page.get_by_label("餐廳介紹", exact=True).fill("p3 餐廳介紹")
    page.get_by_label("餐廳網址", exact=True).fill("https://food.example.com/p3")
    page.get_by_role("button", name="新增營業時間").click()
    page.get_by_label("營業時間", exact=True).fill(hours)
    page.get_by_role("button", name="新增菜單項目").click()
    page.get_by_label("菜名", exact=True).fill("p3 招牌菜")
    page.get_by_label("菜價", exact=True).fill("120")
    page.get_by_label("菜單說明", exact=True).fill("p3 菜說明")


def _fill_hotel_section(page: Page, tag: str) -> None:
    page.get_by_label("設施說明", exact=True).fill("p3 設施")
    page.get_by_role("button", name="新增房型").click()
    page.get_by_label("房型名稱", exact=True).fill(f"p3房-{tag}")
    page.get_by_label("可住人數", exact=True).fill("2")
    page.get_by_label("房間數", exact=True).fill("5")
    page.get_by_label("房型圖片說明", exact=True).fill("p3 房型圖說")
    page.get_by_test_id("file-room-0").set_input_files(_png(tag))


@pytest.mark.parametrize("item", ["hotel", "food"])
def test_add_food_hotel_product(page: Page, db, make_user, upload_tag, item):
    """新增 hotel：房型圖片選檔案時先 POST /product/images（201），再以回應網址組進 /add 的 product_hotel.rooms[0].image。"""
    title = f"p3-{_tag()}-new{item}"
    pm = make_user(role="product_manager")
    today = datetime.date.today()
    start, end = today + datetime.timedelta(days=10), today + datetime.timedelta(days=12)
    order: list[tuple[str, str]] = []
    page.on("response", lambda r: order.append((r.request.method, urlparse(r.url).path)))
    captured = _capture_add_body(page)
    images: list = []  # 每次 /product/images 的回應
    page.on("response", lambda r: images.append(r) if _is_product_request("POST", "/admin/product/images")(r) else None)
    tour_id = None
    try:
        _login(page, pm)
        _open(page, "#/admin/manage/products/new")
        expect(page.get_by_test_id("admin-product-form")).to_be_visible()
        _fill_product_form(page, title, start, end, item)
        # 特色圖片欄位只有行程／景點的子表單用；新增時後端要求十張，所以 food／hotel 仍有十個檔案欄
        if item == "hotel":
            _fill_hotel_section(page, upload_tag)
        else:
            _fill_food_section(page)
        # 房型圖的 201 回應在點擊當下就用 expect_response 取得、當場讀出本文（換頁之後回應本文可能已不可讀）
        img_wait = (
            page.expect_response(_is_product_request("POST", "/admin/product/images"))
            if item == "hotel" else contextlib.nullcontext()
        )
        img_status, img_body = None, None
        with img_wait as img, page.expect_response(_is_product_request("POST", "/admin/product/add")) as add:
            page.get_by_role("button", name="儲存", exact=True).click()
            if item == "hotel":
                img_status, img_body = img.value.status, img.value.json()
        assert add.value.status == 201, add.value.text()
        tour_id = _tour_id_by_title(db, title)
        assert tour_id is not None
        kind = db.execute("SELECT type, item FROM tour WHERE tour_id = %s", (tour_id,)).fetchone()
        assert kind == ("backpacker", item)
        if item == "hotel":
            assert ("POST", "/api/v1/admin/product/images") in order
            assert order.index(("POST", "/api/v1/admin/product/images")) < order.index(("POST", "/api/v1/admin/product/add"))
            rooms = json.loads(_multipart_field(captured["body"], "product_hotel"))["rooms"]
            assert len(rooms) == 1
            url = rooms[0]["image"]
            assert url.endswith(f"-{upload_tag}.png"), url
            # 房型圖網址就是 /product/images 的 201 回應（不是別處來的字串）
            assert len(images) == 1
            assert img_status == 201, img_body
            assert img_body["data"][0]["url"] == url
            row = db.execute(
                "SELECT r.title, r.capacity, r.room_count, r.image FROM hotel_room r JOIN hotel h USING (hotel_id) WHERE h.tour_id = %s",
                (tour_id,),
            ).fetchall()
            assert row == [(f"p3房-{upload_tag}", 2, 5, url)]
        else:
            assert ("POST", "/api/v1/admin/product/images") not in order  # 沒有房型圖，不該上傳
            menu = db.execute(
                "SELECT m.name, m.price FROM restaurant_menu m JOIN restaurant r USING (restaurant_id) WHERE r.tour_id = %s",
                (tour_id,),
            ).fetchall()
            assert menu == [("p3 招牌菜", 120)]
            hours = db.execute(
                "SELECT b.week, b.business_hours FROM restaurant_business b JOIN restaurant r USING (restaurant_id) WHERE r.tour_id = %s",
                (tour_id,),
            ).fetchall()
            assert hours == [("Monday", "11:00~14:00")]
    finally:
        try:
            tour_id = tour_id or _tour_id_by_title(db, title)
            if tour_id:
                delete_tour(db, tour_id)
        finally:
            _remove_product_upload_dir(title)


def test_add_switching_item_does_not_upload_stale_room_file(page: Page, db, make_user, upload_tag):
    """先選飯店、替房型選了檔案，再改成餐廳：殘留的房型檔不可被上傳。"""
    title = f"p3-{_tag()}-switch"
    pm = make_user(role="product_manager")
    today = datetime.date.today()
    start, end = today + datetime.timedelta(days=10), today + datetime.timedelta(days=12)
    uploads = []
    page.on("request", lambda r: uploads.append(r.url) if r.method == "POST" and r.url.endswith("/admin/product/images") else None)
    tour_id = None
    try:
        _login(page, pm)
        _open(page, "#/admin/manage/products/new")
        expect(page.get_by_test_id("admin-product-form")).to_be_visible()
        _fill_product_form(page, title, start, end, "hotel")
        _fill_hotel_section(page, upload_tag)
        page.get_by_label("小分類", exact=True).select_option(value="food")
        expect(page.get_by_test_id("admin-product-restaurant")).to_be_visible()
        expect(page.get_by_test_id("admin-product-hotel")).to_have_count(0)
        _fill_food_section(page)
        with page.expect_response(_is_product_request("POST", "/admin/product/add")) as add:
            page.get_by_role("button", name="儲存", exact=True).click()
        assert add.value.status == 201, add.value.text()
        tour_id = _tour_id_by_title(db, title)
        assert db.execute("SELECT item FROM tour WHERE tour_id = %s", (tour_id,)).fetchone()[0] == "food"
        assert uploads == []
    finally:
        try:
            tour_id = tour_id or _tour_id_by_title(db, title)
            if tour_id:
                delete_tour(db, tour_id)
        finally:
            _remove_product_upload_dir(title)


def test_add_switching_item_back_and_forth_does_not_upload_old_room_file(page: Page, db, make_user, upload_tag):
    """hotel 選了房型檔 -> food -> 回到 hotel：房型列不再帶著舊檔（畫面沒有檔案），送出時不會上傳舊檔。"""
    title = f"p3-{_tag()}-roundtrip"
    pm = make_user(role="product_manager")
    today = datetime.date.today()
    start, end = today + datetime.timedelta(days=10), today + datetime.timedelta(days=12)
    uploads = []
    page.on("request", lambda r: uploads.append(r.url) if r.method == "POST" and r.url.endswith("/admin/product/images") else None)
    captured = _capture_add_body(page)
    tour_id = None
    try:
        _login(page, pm)
        _open(page, "#/admin/manage/products/new")
        expect(page.get_by_test_id("admin-product-form")).to_be_visible()
        _fill_product_form(page, title, start, end, "hotel")
        _fill_hotel_section(page, upload_tag)
        page.get_by_label("小分類", exact=True).select_option(value="food")
        expect(page.get_by_test_id("admin-product-hotel")).to_have_count(0)
        page.get_by_label("小分類", exact=True).select_option(value="hotel")
        expect(page.get_by_test_id("file-room-0")).to_have_count(1)
        assert page.get_by_test_id("file-room-0").evaluate("el => el.files.length") == 0  # 畫面上沒有選檔
        with page.expect_response(_is_product_request("POST", "/admin/product/add")) as add:
            page.get_by_role("button", name="儲存", exact=True).click()
        assert uploads == []  # 畫面沒有檔案，就不能上傳舊檔
        # 房型圖沒有檔案也沒有網址：後端以 400 拒絕（不是靜默成功）
        assert add.value.status == 400, add.value.text()
        assert add.value.json()["message"] == "「image」不可為空"
        rooms = json.loads(_multipart_field(captured["body"], "product_hotel"))["rooms"]
        assert [r.get("image") or "" for r in rooms] == [""]
    finally:
        try:
            tour_id = tour_id or _tour_id_by_title(db, title)
            if tour_id:
                delete_tour(db, tour_id)
        finally:
            _remove_product_upload_dir(title)


def test_add_form_shows_backend_400_message(page: Page, db, make_user):
    """新增 food 的營業時間填 9:00~14:00（沒補零）：錯誤框顯示後端的訊息，沒有任何檔案被寫入。"""
    title = f"p3-{_tag()}-bad400"
    pm = make_user(role="product_manager")
    today = datetime.date.today()
    start, end = today + datetime.timedelta(days=10), today + datetime.timedelta(days=12)
    before = set(uploaded_files())
    try:
        _login(page, pm)
        _open(page, "#/admin/manage/products/new")
        expect(page.get_by_test_id("admin-product-form")).to_be_visible()
        _fill_product_form(page, title, start, end, "food")
        _fill_food_section(page, hours="9:00~14:00")
        with page.expect_response(_is_product_request("POST", "/admin/product/add")) as add:
            page.get_by_role("button", name="儲存", exact=True).click()
        assert add.value.status == 400
        message = add.value.json()["message"]
        assert "營業時間" in message
        expect(page.locator(".swal2-popup")).to_contain_text(message)
        assert _tour_id_by_title(db, title) is None
        assert set(uploaded_files()) == before  # 驗證失敗發生在上傳之前，沒有寫入任何檔案
    finally:
        # 失敗路徑（後端意外放行）也不留下行程
        try:
            tour_id = _tour_id_by_title(db, title)
            if tour_id:
                delete_tour(db, tour_id)
        finally:
            _remove_product_upload_dir(title)


def test_add_form_item_options_follow_type(page: Page, make_user):
    """新增表單的小分類依大分類限制：旅遊團只能行程；自助旅行只能景點／餐廳／飯店（後端沒有交叉檢查，由前端擋）。"""
    _login(page, make_user(role="product_manager"))
    _open(page, "#/admin/manage/products/new")
    expect(page.get_by_test_id("admin-product-form")).to_be_visible()
    type_select = page.get_by_label("大分類", exact=True)
    item_options = page.get_by_label("小分類", exact=True).locator("option")
    expect(type_select).to_have_value("tourgroup")  # 預設旅遊團
    expect(item_options).to_have_text(["行程"])
    type_select.select_option(value="backpacker")
    expect(item_options).to_have_text(["景點", "餐廳", "飯店"])
    expect(page.get_by_label("小分類", exact=True)).to_have_value("spot")  # 原本的 travel 不合法，自動換成第一個合法的
    page.get_by_label("小分類", exact=True).select_option(value="hotel")
    expect(page.get_by_test_id("admin-product-hotel")).to_be_visible()
    type_select.select_option(value="tourgroup")
    expect(item_options).to_have_text(["行程"])
    expect(page.get_by_label("小分類", exact=True)).to_have_value("travel")
    expect(page.get_by_test_id("admin-product-hotel")).to_have_count(0)  # 子表單跟著換
    expect(page.get_by_test_id("admin-product-detail")).to_be_visible()


def test_edit_submit_unexpected_error_shows_generic_box(page: Page, db, make_user, make_tour, upload_tag):
    """非 axios 錯誤（上傳回應少了 url，前端自己丟 TypeError）不可靜默結束：顯示通用錯誤框，且沒有送 PATCH。"""
    pm = make_user(role="product_manager")
    tour = make_tour()
    patches = []
    page.on("request", lambda r: patches.append(r) if r.method == "PATCH" else None)
    page.route(
        "**/admin/product/images",
        lambda route: route.fulfill(
            status=201, content_type="application/json", body=json.dumps({"status": "success", "message": "上傳成功", "data": []})
        ),
    )
    _login(page, pm)
    _open_edit(page, tour["tour_id"], tour["title"])
    page.get_by_test_id("file-product_cover_image").set_input_files(_png(upload_tag))
    with page.expect_response(_is_product_request("POST", "/admin/product/images")):
        page.get_by_role("button", name="儲存", exact=True).click()
    expect(page.locator(".swal2-popup")).to_contain_text("儲存失敗")
    assert patches == []
    # 對照：錯誤框關掉後可以再按儲存（busy 已還原）
    _confirm(page)
    expect(page.get_by_role("button", name="儲存", exact=True)).to_be_enabled()


# ---------- 刪除、上下架 ----------


def test_delete_blocked_product_shows_reason(page: Page, db, make_user, make_tour, make_order):
    pm = make_user(role="product_manager")
    tag = _tag()
    blocked = make_tour(title=f"p3-{tag}-blocked")
    free = make_tour(title=f"p3-{tag}-free")
    make_order(make_user(), blocked["tour_id"], payment_status=1)
    _login(page, pm)
    _open_list(page)
    _search(page, tag)
    expect(page.get_by_test_id("admin-product-row")).to_have_count(2)
    _row(page, blocked["title"]).get_by_role("checkbox").check()
    _row(page, free["title"]).get_by_role("checkbox").check()
    with page.expect_response(_is_product_request("DELETE", "/admin/product")) as resp:
        page.get_by_role("button", name="刪除", exact=True).click()
        _confirm(page)
    assert resp.value.status == 409
    reasons = page.get_by_test_id("admin-product-blocked")
    expect(reasons).to_be_visible()
    # 只列被擋的行程與命中的原因；沒被擋的行程、沒命中的原因都不在這個區塊
    expect(reasons).to_contain_text(blocked["title"])
    expect(reasons).to_contain_text("訂單")
    expect(reasons).not_to_contain_text(free["title"])
    for other in ("購物車", "評論", "秘境分享"):
        expect(reasons).not_to_contain_text(other)
    expect(page.locator(".swal2-popup")).to_contain_text("改用下架")
    _confirm(page)
    # 整批都沒刪
    assert _tour_id_by_title(db, blocked["title"]) and _tour_id_by_title(db, free["title"])

    # 對照：只選沒被引用的那筆，刪除成功
    expect(_row(page, free["title"])).to_have_count(1)
    _row(page, blocked["title"]).get_by_role("checkbox").uncheck()  # 409 後選取仍保留，先取消被擋的那筆
    expect(_row(page, free["title"]).get_by_role("checkbox")).to_be_checked()
    with page.expect_response(_is_product_request("DELETE", "/admin/product")) as ok:
        page.get_by_role("button", name="刪除", exact=True).click()
        _confirm(page)
    assert ok.value.status == 200
    assert _tour_id_by_title(db, free["title"]) is None
    expect(_row(page, free["title"])).to_have_count(0)
    expect(_row(page, blocked["title"])).to_have_count(1)


def test_delete_409_without_data_shows_message_only(page: Page, db, make_user, make_tour, make_order):
    """防禦用的 409 不帶 data：Swal 顯示 message、沒有被擋清單；對照組：真正的 409 才有 admin-product-blocked。"""
    pm = make_user(role="product_manager")
    tag = _tag()
    plain = make_tour(title=f"p3-{tag}-plain")
    blocked = make_tour(title=f"p3-{tag}-blocked")
    make_order(make_user(), blocked["tour_id"], payment_status=1)
    message = "防禦用的衝突訊息（不帶 data）"
    _login(page, pm)
    _open_list(page)
    _search(page, tag)
    expect(page.get_by_test_id("admin-product-row")).to_have_count(2)

    # 對照組：真正的 409 帶 data.blocked，清單出現
    _row(page, blocked["title"]).get_by_role("checkbox").check()
    with page.expect_response(_is_product_request("DELETE", "/admin/product")) as real:
        page.get_by_role("button", name="刪除", exact=True).click()
        _confirm(page)
    assert real.value.status == 409
    assert real.value.json()["data"]["blocked"]
    expect(page.get_by_test_id("admin-product-blocked")).to_have_count(1)
    _confirm(page)
    expect(page.locator(".swal2-popup")).to_have_count(0)

    # 實驗組：同一支 DELETE 被改寫成只帶 message 的 409
    page.route(
        "**/admin/product",
        lambda route: route.fulfill(
            status=409, content_type="application/json", body=json.dumps({"status": "failed", "message": message})
        )
        if route.request.method == "DELETE"
        else route.fallback(),
    )
    with page.expect_response(_is_product_request("DELETE", "/admin/product")) as fake:
        page.get_by_role("button", name="刪除", exact=True).click()
        _confirm(page)
    assert fake.value.status == 409 and "data" not in fake.value.json()
    expect(page.locator(".swal2-popup")).to_contain_text(message)
    expect(page.get_by_test_id("admin-product-blocked")).to_have_count(0)
    assert _tour_id_by_title(db, blocked["title"]) and _tour_id_by_title(db, plain["title"])


def test_batch_status_buttons(page: Page, db, make_user, make_tour):
    pm = make_user(role="product_manager")
    tag = _tag()
    on = make_tour(title=f"p3-{tag}-on", status=1)
    off = make_tour(title=f"p3-{tag}-off", status=2)
    _login(page, pm)
    _open_list(page)
    _search(page, tag)
    expect(_row(page, on["title"])).to_contain_text("上架")
    expect(_row(page, off["title"])).to_contain_text("下架")
    for t in (on, off):
        _row(page, t["title"]).get_by_role("checkbox").check()
    with page.expect_response(_is_product_request("PATCH", "/admin/product/status")) as resp:
        page.get_by_role("button", name="上架", exact=True).click()
    assert resp.value.status == 200
    sent = resp.value.request.post_data_json
    assert set(sent) == {"tour_ids", "tour_status"} and sent["tour_status"] == "1"
    assert sorted(sent["tour_ids"]) == sorted([on["tour_id"], off["tour_id"]])
    assert [_status_of(db, t["tour_id"]) for t in (on, off)] == [1, 1]
    expect(_row(page, off["title"])).to_contain_text("上架")
    for t in (on, off):
        _row(page, t["title"]).get_by_role("checkbox").check()
    with page.expect_response(_is_product_request("PATCH", "/admin/product/status")) as resp:
        page.get_by_role("button", name="下架", exact=True).click()
    assert resp.value.status == 200
    assert [_status_of(db, t["tour_id"]) for t in (on, off)] == [2, 2]
    expect(_row(page, on["title"])).to_contain_text("下架")


# ---------- 列表：篩選與分頁 ----------


def test_products_list_filters_and_paging(page: Page, db, make_user, make_tour):
    pm = make_user(role="product_manager")
    tag = _tag()
    tours = [make_tour(title=f"p3-{tag}-{i:02d}", status=1) for i in range(21)]
    off = make_tour(title=f"p3-{tag}-off", status=2)
    today = str(db.execute("SELECT (now() AT TIME ZONE 'Asia/Taipei')::date").fetchone()[0])
    for i, t in enumerate(tours):  # 讓排序穩定：tours[0] 最新
        db.execute("UPDATE tour SET created_at = now() - make_interval(secs => %s) WHERE tour_id = %s", (i + 1, t["tour_id"]))
    _login(page, pm)
    _open_list(page)

    q = _search(page, tag)
    assert q["keyword"] == [tag] and "status" not in q and "create_date" not in q
    rows = page.get_by_test_id("admin-product-row")
    expect(page.get_by_text("共 22 筆")).to_be_visible()
    expect(rows).to_have_count(20)
    with page.expect_response(_is_list_request) as info:
        page.get_by_role("button", name="下一頁").click()
    assert _query(info.value)["page"] == ["2"]
    expect(rows).to_have_count(2)
    expect(page.get_by_role("button", name="下一頁")).to_be_disabled()

    # 狀態：下架只剩一筆
    page.get_by_label("上下架狀態", exact=True).select_option(label="下架")
    q = _search(page)
    assert q["status"] == ["2"]
    expect(page.get_by_text("共 1 筆")).to_be_visible()
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text(off["title"])
    # 建立日期（Asia/Taipei 日曆日）
    page.get_by_label("建立日期", exact=True).fill(today)
    q = _search(page)
    assert q["create_date"] == [today] and q["status"] == ["2"]
    expect(rows).to_have_count(1)

    # 清空全部篩選：三個 key 都不送（空字串的 create_date 後端回 400），請求是 200，列表恢復成全體
    page.get_by_label("上下架狀態", exact=True).select_option(label="全部")
    page.get_by_label("建立日期", exact=True).fill("")
    resp = _search_resp(page, "")
    q = _query(resp)
    assert not {"status", "keyword", "create_date"} & set(q)
    total = resp.json()["data"]["total"]
    assert total == db.execute("SELECT count(*) FROM tour").fetchone()[0]
    assert total > 22
    expect(page.get_by_text(f"共 {total} 筆")).to_be_visible()
    expect(page.get_by_text("共 1 筆")).to_have_count(0)
    expect(page.locator(".swal2-popup")).to_have_count(0)


# ---------- 權限 ----------


def _open_list_with_row(page: Page, user: dict, tour: dict):
    _login(page, user)
    _open_list(page)
    _search(page, tour["title"])
    row = _row(page, tour["title"])
    expect(row).to_have_count(1)  # 載入完成後才會出現的錨點
    return row


def test_product_manager_sees_products_write_controls(page: Page, make_user, make_tour):
    """對照組：有 product:write 的角色看得到全部寫入控制。"""
    tour = make_tour()
    row = _open_list_with_row(page, make_user(role="product_manager"), tour)
    expect(page.get_by_role("link", name="新增行程", exact=True)).to_have_count(1)
    for name in ("上架", "下架", "刪除"):
        expect(page.get_by_role("button", name=name, exact=True)).to_have_count(1)
    expect(row.get_by_role("link", name="編輯", exact=True)).to_have_count(1)
    expect(row.get_by_role("checkbox")).to_have_count(1)


def test_support_sees_products_read_only(page: Page, make_user, make_tour):
    """support 只有 product:read：同一份列表看得到，但沒有任何寫入控制；直接開新增頁會被導回儀表板。"""
    tour = make_tour()
    row = _open_list_with_row(page, make_user(role="support"), tour)
    expect(row).to_contain_text("上架")
    expect(page.get_by_role("link", name="新增行程", exact=True)).to_have_count(0)
    for name in ("上架", "下架", "刪除"):
        expect(page.get_by_role("button", name=name, exact=True)).to_have_count(0)
    expect(row.get_by_role("link", name="編輯", exact=True)).to_have_count(0)
    expect(row.get_by_role("checkbox")).to_have_count(0)
    _open(page, "#/admin/manage/products/new")
    expect(page).to_have_url(re.compile(r"/#/admin/manage/dashboard$"))
