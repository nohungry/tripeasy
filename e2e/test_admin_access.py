"""後台守衛、依權限的選單、Header 工作人員入口（P6a Task 4）。"""

import json
import re

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import EXPIRED, FRONTEND_BASE, TEST_PASSWORD, login_token

ROLE_LABEL = {
    "admin": "超級管理員",
    "product_manager": "商品管理員",
    "marketing": "行銷",
    "support": "客服",
}

MENU_BY_ROLE = {
    "admin": {"dashboard", "products", "orders", "members"},
    "product_manager": {"dashboard", "products"},
    "marketing": {"dashboard", "members"},
    "support": {"dashboard", "products", "orders", "members"},
}


def _login(page: Page, user: dict) -> None:
    """在頁面腳本執行前寫入 token（沿用 test_trade_flow 的 _login）。"""
    token = login_token(user)
    page.add_init_script(
        f"localStorage.setItem('authToken', {json.dumps(token)}); localStorage.setItem('userName', 'e2e-user');"
    )


def _open(page: Page, hash_path: str) -> None:
    page.goto(f"{FRONTEND_BASE}/{hash_path}", wait_until="domcontentloaded")


def test_member_typing_admin_url_goes_home(page: Page, make_user):
    _login(page, make_user())
    _open(page, "#/admin/manage/dashboard")
    expect(page).to_have_url(re.compile(r"/#/$"))


def test_guest_admin_url_goes_login(page: Page):
    _open(page, "#/admin/manage/dashboard")
    expect(page).to_have_url(re.compile(r"/#/admin/login$"))


def test_staff_sees_admin_link_not_member_links(page: Page, make_user):
    _login(page, make_user(role="product_manager"))
    _open(page, "#/")
    expect(page.get_by_test_id("header-admin-link").first).to_be_visible()
    expect(page.get_by_role("link", name="購物車")).to_have_count(0)
    expect(page.get_by_role("link", name="會員資訊")).to_have_count(0)


@pytest.mark.parametrize("role", list(MENU_BY_ROLE))
def test_dashboard_shows_role_and_menu(page: Page, make_user, role):
    _login(page, make_user(role=role))
    _open(page, "#/admin/manage/dashboard")
    expect(page.get_by_test_id("admin-current-role")).to_have_text(ROLE_LABEL[role])
    expect(page.locator('[data-testid^="admin-menu-"]')).to_have_count(len(MENU_BY_ROLE[role]))
    ids = {
        (el.get_attribute("data-testid") or "").removeprefix("admin-menu-")
        for el in page.locator('[data-testid^="admin-menu-"]').all()
    }
    assert ids == MENU_BY_ROLE[role]


WEBSITE_HEADING = {"website": "這是網站管理頁面"}


@pytest.mark.parametrize("page_name", ["website", "service"])
@pytest.mark.parametrize("role", list(MENU_BY_ROLE))
def test_only_admin_can_open_website_and_service(page: Page, make_user, role, page_name):
    _login(page, make_user(role=role))
    _open(page, f"#/admin/manage/{page_name}")
    # 先等「導覽完成才會出現」的錨點：後台版面的角色標籤。守衛的預取是非同步，
    # 只斷言 URL 會在導向前就通過（goto 後 URL 本來就是目標）。
    expect(page.get_by_test_id("admin-current-role")).to_have_text(ROLE_LABEL[role])
    if role == "admin":
        expect(page).to_have_url(re.compile(rf"/#/admin/manage/{page_name}$"))
        if page_name == "website":
            expect(page.get_by_role("heading", name=WEBSITE_HEADING[page_name])).to_be_visible()
        else:
            expect(page.get_by_placeholder("我想問...")).to_be_visible()
    else:
        expect(page).to_have_url(re.compile(r"/#/admin/manage/dashboard$"))
        expect(page.get_by_role("heading", name="儀表板")).to_be_visible()


def test_staff_login_lands_on_dashboard(page: Page, make_user):
    user = make_user(role="product_manager")
    _open(page, "#/admin/login")
    page.get_by_placeholder("請輸入 Email").fill(user["email"])
    page.get_by_placeholder("請輸入密碼").fill(TEST_PASSWORD)
    page.get_by_role("button", name="登入", exact=True).click()
    page.wait_for_url("**/#/admin/manage/dashboard", timeout=10_000)


# ---------- 權限分支（meta.permission）與 role 轉址：多為回歸測試 ----------


@pytest.mark.parametrize(
    "role,target",
    [("product_manager", "orders"), ("product_manager", "members"), ("marketing", "products")],
)
def test_staff_without_permission_goes_dashboard(page: Page, make_user, role, target):
    _login(page, make_user(role=role))
    _open(page, f"#/admin/manage/{target}")
    expect(page.get_by_test_id("admin-current-role")).to_have_text(ROLE_LABEL[role])
    expect(page).to_have_url(re.compile(r"/#/admin/manage/dashboard$"))
    expect(page.get_by_role("heading", name="儀表板")).to_be_visible()


def test_member_opening_products_goes_home(page: Page, make_user):
    _login(page, make_user())
    _open(page, "#/admin/manage/products")
    expect(page).to_have_url(re.compile(r"/#/$"))
    expect(page.get_by_test_id("admin-current-role")).to_have_count(0)


@pytest.mark.parametrize(
    "role,target",
    [("product_manager", "products")],
)
def test_staff_with_permission_opens_products_page(page: Page, make_user, role, target):
    _login(page, make_user(role=role))
    _open(page, f"#/admin/manage/{target}")
    expect(page.get_by_role("heading", name="商品管理")).to_be_visible()
    expect(page.get_by_text("建置中")).to_have_count(0)
    expect(page).to_have_url(re.compile(rf"/#/admin/manage/{target}$"))


def test_support_opens_orders_page(page: Page, make_user):
    _login(page, make_user(role="support"))
    _open(page, "#/admin/manage/orders")
    expect(page.get_by_role("heading", name="訂單管理")).to_be_visible()
    expect(page.get_by_text("建置中")).to_have_count(0)
    expect(page).to_have_url(re.compile(r"/#/admin/manage/orders$"))


def test_product_manager_cannot_open_orders(page: Page, make_user):
    _login(page, make_user(role="product_manager"))
    _open(page, "#/admin/manage/dashboard")
    expect(page.get_by_test_id("admin-current-role")).to_have_text("商品管理員")
    expect(page.get_by_test_id("admin-menu-orders")).to_have_count(0)
    # 先離開 SPA 再整頁載入訂單網址，避免同文件 hash 導覽的時序依賴
    page.goto("about:blank")
    _open(page, "#/admin/manage/orders")
    page.wait_for_url("**/#/admin/manage/dashboard")
    expect(page.get_by_role("heading", name="儀表板")).to_be_visible()
    expect(page.get_by_role("heading", name="訂單管理")).to_have_count(0)


def test_role_page_redirects_to_members_for_admin(page: Page, make_user):
    _login(page, make_user(role="admin"))
    _open(page, "#/admin/manage/role")
    expect(page.get_by_role("heading", name="會員管理")).to_be_visible()
    expect(page).to_have_url(re.compile(r"/#/admin/manage/members$"))


def test_role_page_redirects_product_manager_to_dashboard(page: Page, make_user):
    _login(page, make_user(role="product_manager"))
    _open(page, "#/admin/manage/role")
    expect(page.get_by_role("heading", name="儀表板")).to_be_visible()
    expect(page).to_have_url(re.compile(r"/#/admin/manage/dashboard$"))


def test_logged_in_staff_opening_login_goes_dashboard(page: Page, make_user):
    _login(page, make_user(role="product_manager"))
    _open(page, "#/admin/login")
    expect(page).to_have_url(re.compile(r"/#/admin/manage/dashboard$"))
    expect(page.get_by_role("heading", name="儀表板")).to_be_visible()


# ---------- /admin/manage 父層 ----------


def test_guest_opening_manage_root_goes_login(page: Page):
    _open(page, "#/admin/manage")
    expect(page).to_have_url(re.compile(r"/#/admin/login$"))
    expect(page.get_by_test_id("admin-current-role")).to_have_count(0)


def test_staff_opening_manage_root_goes_dashboard(page: Page, make_user):
    _login(page, make_user(role="product_manager"))
    _open(page, "#/admin/manage")
    expect(page.get_by_role("heading", name="儀表板")).to_be_visible()
    expect(page).to_have_url(re.compile(r"/#/admin/manage/dashboard$"))


# ---------- 過期 token：一律導 /admin/login 並清掉 authToken ----------


def _login_expired(page: Page, user: dict) -> None:
    token = login_token(user, exp_delta=EXPIRED)
    page.add_init_script(f"localStorage.setItem('authToken', {json.dumps(token)});")


def test_expired_token_opening_admin_directly_goes_login(page: Page, make_user):
    _login_expired(page, make_user(role="product_manager"))
    _open(page, "#/admin/manage/dashboard")
    expect(page).to_have_url(re.compile(r"/#/admin/login$"))
    expect(page.get_by_role("heading", name="會員登入")).to_be_visible()
    assert page.evaluate("localStorage.getItem('authToken')") is None


def test_expired_token_other_page_then_in_site_navigation_goes_login(page: Page, make_user):
    _login_expired(page, make_user(role="product_manager"))
    # forgotpw 不會發帶 token 的其他 API（首頁的 401 會被 interceptor 登出，破壞情境）；
    # 等頁面內容出現代表 router 已就緒，之後的 hash 變更才會被當成站內導覽。
    with page.expect_response("**/login/status"):
        _open(page, "#/admin/forgotpw")
    expect(page.get_by_role("heading", name="忘記密碼")).to_be_visible()
    assert page.evaluate("localStorage.getItem('authToken')") is not None
    page.evaluate("location.hash = '#/admin/manage/dashboard'")
    expect(page).to_have_url(re.compile(r"/#/admin/login$"))
    expect(page.get_by_role("heading", name="會員登入")).to_be_visible()
    assert page.evaluate("localStorage.getItem('authToken')") is None


# ---------- Header ----------

MEMBER_LINKS = ["會員資訊", "會員等級", "個人偏好設定", "個人訂單查看", "收藏"]


def test_staff_header_hides_cart_and_all_member_links(page: Page, make_user):
    _login(page, make_user(role="product_manager"))
    _open(page, "#/")
    expect(page.get_by_test_id("header-admin-link").first).to_be_visible()
    for name in ["購物車", *MEMBER_LINKS]:
        expect(page.get_by_role("link", name=name, exact=True)).to_have_count(0)


def test_member_header_shows_cart_and_member_links_without_admin_link(page: Page, make_user):
    _login(page, make_user())
    _open(page, "#/")
    expect(page.get_by_role("link", name="購物車", exact=True).first).to_be_visible()
    for name in MEMBER_LINKS:
        expect(page.get_by_role("link", name=name, exact=True).first).to_be_attached()
    expect(page.get_by_test_id("header-admin-link")).to_have_count(0)


def test_staff_mobile_header_has_admin_link_only(page: Page, make_user):
    page.set_viewport_size({"width": 800, "height": 900})
    _login(page, make_user(role="product_manager"))
    _open(page, "#/")
    page.get_by_test_id("header-mobile-toggle").click()
    expect(page.locator('[data-testid="header-admin-link"]:visible')).to_have_count(1)
    for name in ["購物車", *MEMBER_LINKS]:
        expect(page.get_by_role("link", name=name, exact=True)).to_have_count(0)
    # 手機版使用者列右側連到會員中心的箭頭入口也要隱藏
    expect(page.get_by_test_id("header-mobile-profile-link")).to_have_count(0)


def test_member_mobile_header_shows_profile_arrow(page: Page, make_user):
    """對照案例：一般會員在手機 viewport 看得到箭頭入口，staff 案例的 count==0 才有鑑別力。"""
    page.set_viewport_size({"width": 800, "height": 900})
    _login(page, make_user())
    _open(page, "#/")
    page.get_by_test_id("header-mobile-toggle").click()
    expect(page.get_by_test_id("header-mobile-profile-link")).to_be_visible()


def test_staff_logout_from_admin_layout_restores_member_header(page: Page, make_user):
    _login(page, make_user(role="product_manager"))
    _open(page, "#/admin/manage/dashboard")
    expect(page.get_by_test_id("admin-current-role")).to_be_visible()
    page.get_by_text("登出", exact=True).click()
    expect(page).to_have_url(re.compile(r"/#/$"))
    expect(page.get_by_test_id("header-admin-link")).to_have_count(0)
    expect(page.get_by_role("link", name="購物車", exact=True).first).to_be_visible()


def test_staff_login_does_not_persist_role_or_permissions(page: Page, make_user):
    user = make_user(role="product_manager")
    _open(page, "#/admin/login")
    page.get_by_placeholder("請輸入 Email").fill(user["email"])
    page.get_by_placeholder("請輸入密碼").fill(TEST_PASSWORD)
    page.get_by_role("button", name="登入", exact=True).click()
    page.wait_for_url("**/#/admin/manage/dashboard", timeout=10_000)
    expect(page.get_by_test_id("admin-current-role")).to_have_text("商品管理員")
    dump = page.evaluate("JSON.stringify(Object.fromEntries(Object.entries(localStorage)))")
    keys = list(json.loads(dump))
    assert not [k for k in keys if "role" in k.lower() or "permission" in k.lower()], keys
    # 值也不能是 role／permissions 內容（token 本身除外）
    values = [v for k, v in json.loads(dump).items() if k != "authToken"]
    assert not [v for v in values if "product_manager" in v or "product:read" in v], values
