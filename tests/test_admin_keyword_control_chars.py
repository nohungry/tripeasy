"""P6a final fix round：後台三支列表（會員、訂單、商品）的 keyword 含控制字元（NUL 等）時回 400，不是 500（PG 22021）。
只用 make_user(role="admin")，不寫 seed。"""
import pytest

from conftest import auth_header

PATHS = [
    "/api/v1/admin/members",
    "/api/v1/admin/orders",
    "/api/v1/admin/product",
]
# 直接拼原始 query string，確保送出的是 percent-encoded 的控制字元
KEYWORDS = ["%00", "a%00b", "%1f", "a%0ab", "%7f"]
MESSAGE = "「關鍵字」含有不允許的字元"


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("kw", KEYWORDS)
def test_admin_list_keyword_control_char_is_400(api, make_user, path, kw):
    admin = make_user(role="admin")
    r = api.get(f"{path}?keyword={kw}", headers=auth_header(admin))
    assert r.status_code == 400, f"{path} keyword={kw}：{r.status_code} {r.text[:200]}"
    assert r.json()["message"] == MESSAGE, r.text


@pytest.mark.parametrize("path", PATHS)
def test_admin_list_keyword_normal_text_still_ok(api, make_user, path):
    admin = make_user(role="admin")
    r = api.get(f"{path}?keyword=%E6%B8%AC%E8%A9%A6", headers=auth_header(admin))  # 測試
    assert r.status_code == 200, r.text
