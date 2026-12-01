"""後台守衛、依權限的選單、Header 工作人員入口（P6a Task 4）。"""

import json
import re

import pytest
from playwright.sync_api import Page, expect

from e2e.conftest import FRONTEND_BASE, TEST_PASSWORD, login_token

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


@pytest.mark.parametrize("page_name", ["website", "service"])
@pytest.mark.parametrize("role", list(MENU_BY_ROLE))
def test_only_admin_can_open_website_and_service(page: Page, make_user, role, page_name):
    _login(page, make_user(role=role))
    _open(page, f"#/admin/manage/{page_name}")
    if role == "admin":
        expect(page).to_have_url(re.compile(rf"/#/admin/manage/{page_name}$"))
    else:
        expect(page).to_have_url(re.compile(r"/#/admin/manage/dashboard$"))


def test_staff_login_lands_on_dashboard(page: Page, make_user):
    user = make_user(role="product_manager")
    _open(page, "#/admin/login")
    page.get_by_placeholder("請輸入 Email").fill(user["email"])
    page.get_by_placeholder("請輸入密碼").fill(TEST_PASSWORD)
    page.get_by_role("button", name="登入", exact=True).click()
    page.wait_for_url("**/#/admin/manage/dashboard", timeout=10_000)
