"""後台會員頁：列表、詳情、換角色（P6a Task 9）。

寫入一律只對 make_user 建立的帳號（GC9）。斷言「不存在」前先等只有載入完成才會出現的錨點。
"""

import json
import re
import uuid

import pytest
from playwright.sync_api import Browser, Page, expect

from e2e.conftest import FRONTEND_BASE, login_token

ROLE_LABEL = {
    "admin": "超級管理員",
    "product_manager": "商品管理員",
    "marketing": "行銷",
    "support": "客服",
    "User": "一般會員",
}

# 與 TEST_PASSWORD_HASH 不同的 bcrypt 形狀字串：pwv（密碼指紋）因此不符
OTHER_PASSWORD_HASH = "$2b$10$Gv8aWHvXWoOcP9b.gyVTl.vEznO/bXW1hLig..ZaTtEgRMmJGuIlH"


def _login(page: Page, user: dict) -> None:
    token = login_token(user)
    page.add_init_script(
        f"localStorage.setItem('authToken', {json.dumps(token)}); localStorage.setItem('userName', 'e2e-user');"
    )


def _open(page: Page, hash_path: str) -> None:
    page.goto(f"{FRONTEND_BASE}/{hash_path}", wait_until="domcontentloaded")


def _tagged_members(db, make_user, tag: str, roles: list[str]) -> list[dict]:
    """建名字含專屬 tag 的會員，依 roles 逐一指定角色。"""
    users = [make_user(role=r) for r in roles]
    for i, u in enumerate(users):
        db.execute('UPDATE "user" SET name = %s WHERE user_id = %s', (f"e2e-{tag}-{i}", u["user_id"]))
    return users


def _search(page: Page, keyword: str) -> None:
    page.get_by_placeholder("搜尋姓名或 Email").fill(keyword)
    page.get_by_role("button", name="搜尋", exact=True).click()


def test_admin_lists_and_filters_members(page: Page, db, make_user):
    admin = make_user(role="admin")
    tag = uuid.uuid4().hex[:8]
    # 21 位：20 位 User（第 1 頁滿 20 筆）＋ 1 位 support；排序為 created_at DESC，support 最後建立會在第 1 頁
    _tagged_members(db, make_user, tag, ["User"] * 20 + ["support"])
    _login(page, admin)
    _open(page, "#/admin/manage/members")

    rows = page.get_by_test_id("admin-member-row")
    # 錨點：列表載入完成（第 1 頁滿 20 筆，limit=20）
    expect(rows).to_have_count(20)

    with page.expect_response(
        lambda r: r.request.method == "GET" and "/admin/members" in r.url and f"keyword=e2e-{tag}" in r.url
    ) as resp:
        _search(page, f"e2e-{tag}")
    assert resp.value.status == 200
    # 只有搜尋完成才成立：總數為 21（搜尋前是全庫會員數）
    expect(page.get_by_text("共 21 位")).to_be_visible()
    expect(rows.first).to_contain_text(f"e2e-{tag}-20")
    expect(rows).to_have_count(20)

    # 分頁：第 2 頁剩 1 筆；到最後一頁不能再下一頁，回上一頁又是 20 筆
    page.get_by_role("button", name="下一頁").click()
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text(f"e2e-{tag}-0")
    expect(page.get_by_role("button", name="下一頁")).to_be_disabled()
    page.get_by_role("button", name="上一頁").click()
    expect(rows).to_have_count(20)
    expect(page.get_by_role("button", name="上一頁")).to_be_disabled()

    # 角色篩選：只剩 support，列內顯示角色中文
    page.get_by_test_id("admin-member-role-filter").select_option("support")
    expect(rows).to_have_count(1)
    expect(rows.first).to_contain_text("客服")
    expect(rows.first).to_contain_text(f"e2e-{tag}-20")

    # 回到「全部角色」：不帶 role 參數（帶空字串後端回 400），列表恢復
    page.get_by_test_id("admin-member-role-filter").select_option("")
    expect(rows).to_have_count(20)


def test_marketing_can_view_but_not_change_role(page: Page, db, make_user):
    marketing = make_user(role="marketing")
    (target,) = _tagged_members(db, make_user, uuid.uuid4().hex[:8], ["support"])
    _login(page, marketing)
    # 行銷可開會員列表（member:read）：等到有列才算載入完成
    _open(page, "#/admin/manage/members")
    expect(page.get_by_test_id("admin-member-row").first).to_be_visible()
    expect(page).to_have_url(re.compile(r"/#/admin/manage/members$"))
    _open(page, f"#/admin/manage/members/{target['user_id']}")
    # 錨點：詳情載入完成（Email 出現）
    expect(page.get_by_text(target["email"])).to_be_visible()
    expect(page.get_by_test_id("admin-member-role")).to_have_text("客服")
    expect(page.get_by_role("button", name="儲存角色")).to_have_count(0)
    expect(page.get_by_test_id("admin-member-role-select")).to_have_count(0)


def test_admin_cannot_change_own_role_in_ui(page: Page, db, make_user):
    admin = make_user(role="admin")
    (other,) = _tagged_members(db, make_user, uuid.uuid4().hex[:8], ["support"])
    _login(page, admin)
    _open(page, f"#/admin/manage/members/{admin['user_id']}")
    expect(page.get_by_text(admin["email"])).to_be_visible()
    expect(page.get_by_test_id("admin-member-role")).to_have_text("超級管理員")
    expect(page.get_by_test_id("admin-member-role-select")).to_have_count(0)
    expect(page.get_by_role("button", name="儲存角色")).to_have_count(0)

    # 對照：同一位 admin 看別人的詳情，下拉與按鈕都在
    _open(page, f"#/admin/manage/members/{other['user_id']}")
    expect(page.get_by_text(other["email"])).to_be_visible()
    expect(page.get_by_test_id("admin-member-role-select")).to_be_visible()
    expect(page.get_by_role("button", name="儲存角色")).to_be_visible()


def test_admin_changes_role_and_demoted_staff_reload_loses_menu(page: Page, browser: Browser, db, make_user):
    """Review Focus 5（spec §9.5）：被降級的工作人員重新整理後，選單依新角色重算。"""
    admin = make_user(role="admin")
    (support,) = _tagged_members(db, make_user, uuid.uuid4().hex[:8], ["support"])

    ctx = browser.new_context()
    try:
        staff_page = ctx.new_page()
        _login(staff_page, support)
        _open(staff_page, "#/admin/manage/dashboard")
        expect(staff_page.get_by_test_id("admin-current-role")).to_have_text("客服")
        expect(staff_page.get_by_test_id("admin-menu-orders")).to_be_visible()
        expect(staff_page.get_by_test_id("admin-menu-products")).to_be_visible()

        _login(page, admin)
        _open(page, f"#/admin/manage/members/{support['user_id']}")
        expect(page.get_by_text(support["email"])).to_be_visible()
        page.get_by_test_id("admin-member-role-select").select_option("product_manager")
        with page.expect_response(lambda r: r.url.endswith("/admin/members/roles") and r.request.method == "PATCH") as resp:
            page.get_by_role("button", name="儲存角色").click()
        assert resp.value.status == 200
        expect(page.locator(".swal2-popup")).to_contain_text("角色已更新")
        expect(page.get_by_test_id("admin-member-role-select")).to_have_value("product_manager")
        assert db.execute('SELECT role FROM "user" WHERE user_id = %s', (support["user_id"],)).fetchone()[0] == "product_manager"

        staff_page.reload(wait_until="domcontentloaded")
        # 錨點：角色標籤變成新角色，代表 login/status 重新取回
        expect(staff_page.get_by_test_id("admin-current-role")).to_have_text("商品管理員")
        expect(staff_page.get_by_test_id("admin-menu-orders")).to_have_count(0)
        expect(staff_page.get_by_test_id("admin-menu-products")).to_be_visible()
    finally:
        ctx.close()


def test_admin_api_401_redirects_to_login(page: Page, db, make_user):
    admin = make_user(role="admin")
    _login(page, admin)
    _open(page, "#/admin/manage/members")
    # token 此時仍有效：列表載入完成（至少有自己這一列）
    expect(page.get_by_test_id("admin-member-row").first).to_be_visible()
    expect(page).to_have_url(re.compile(r"/#/admin/manage/members$"))

    # 換掉密碼 → pwv 不符 → 之後的 GET /admin/members 回 401
    db.execute('UPDATE "user" SET password = %s WHERE user_id = %s', (OTHER_PASSWORD_HASH, admin["user_id"]))
    with page.expect_response(lambda r: "/admin/members" in r.url and r.status == 401):
        _search(page, "no-such-member")

    page.wait_for_url("**/#/admin/login", timeout=10_000)
    assert page.evaluate("localStorage.getItem('authToken')") is None


@pytest.mark.parametrize("kind,expected", [("not-a-uuid", 400), ("random-uuid", 404)])
def test_member_detail_not_found_shows_inline_message_only(page: Page, make_user, kind, expected):
    """網址 user_id 非 UUID（400）或查無此人（404）：只顯示行內訊息，不跳 Swal。
    兩個案例各自全新頁面載入，且等到對應狀態碼的回應後才斷言。"""
    user_id = "not-a-uuid" if kind == "not-a-uuid" else str(uuid.uuid4())
    _login(page, make_user(role="admin"))
    with page.expect_response(lambda r: f"/admin/members/{user_id}" in r.url and r.status == expected):
        _open(page, f"#/admin/manage/members/{user_id}")
    # 回應已到；行內訊息出現後再斷言沒有 Swal（Swal 與行內訊息在同一個 catch 後渲染）
    expect(page.get_by_text("查無此會員")).to_be_visible()
    expect(page.locator(".swal2-popup")).to_have_count(0)
    expect(page.get_by_role("button", name="儲存角色")).to_have_count(0)


def test_member_detail_server_error_shows_inline_failure(page: Page, make_user):
    _login(page, make_user(role="admin"))
    page.route(
        re.compile(r".*/admin/members/[^/?]+\?.*"),
        lambda route: route.fulfill(status=500, content_type="application/json", body='{"status":"error","message":"x"}'),
    )
    _open(page, f"#/admin/manage/members/{uuid.uuid4()}")
    expect(page.get_by_text("會員資料載入失敗，請稍後再試")).to_be_visible()
    expect(page.get_by_text("查無此會員")).to_have_count(0)
