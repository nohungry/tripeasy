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


# P6a final fix round 2：/admin/product 的 country、region 同樣不可含控制字元（原本回 500）
@pytest.mark.parametrize("field,label", [("country", "國家"), ("region", "地區")])
@pytest.mark.parametrize("val", ["%00", "a%00b", "%1f", "%7f"])
def test_admin_product_country_region_control_char_is_400(api, make_user, field, label, val):
    admin = make_user(role="admin")
    r = api.get(f"/api/v1/admin/product?{field}={val}", headers=auth_header(admin))
    assert r.status_code == 400, f"{field}={val}：{r.status_code} {r.text[:200]}"
    assert r.json()["message"] == f"「{label}」含有不允許的字元", r.text


# 行為釘住：keyword 首尾的換行／tab 會先被 trim，不算控制字元，回 200
@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("kw", ["%0aabc%0a", "%09abc%09", "%0a%09abc"])
def test_admin_list_keyword_edge_whitespace_is_trimmed_ok(api, make_user, path, kw):
    admin = make_user(role="admin")
    r = api.get(f"{path}?keyword={kw}", headers=auth_header(admin))
    assert r.status_code == 200, f"{path} keyword={kw}：{r.status_code} {r.text[:200]}"


# 正向案例：正常的國家與地區值要回 200（pattern 日後寫得過寬、把所有值都拒絕時會被抓到）。seed 唯讀。
def test_admin_product_country_region_normal_values_ok(api, make_user, db):
    row = db.execute(
        "SELECT country, region FROM tour WHERE country IS NOT NULL AND region IS NOT NULL ORDER BY tour_id LIMIT 1"
    ).fetchone()
    assert row, "seed 應有帶國家與地區的行程"
    country, region = row
    admin = make_user(role="admin")
    # 中文值：seed 沒有日本的中文資料，只驗證不被擋（200、空結果）
    r = api.get("/api/v1/admin/product", params={"country": "日本"}, headers=auth_header(admin))
    assert r.status_code == 200, r.text
    # seed 實際存在的值：要查得到
    for params in ({"country": country}, {"region": region}, {"country": country, "region": region}):
        r = api.get("/api/v1/admin/product", params=params, headers=auth_header(admin))
        assert r.status_code == 200, f"{params}：{r.text}"
        assert r.json()["data"]["total"] >= 1, f"{params}：{r.text}"
