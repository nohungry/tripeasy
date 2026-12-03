"""P6a Task 2：後台權限矩陣（端點 × 五種角色）。

ENDPOINTS 是單一來源：每支後台路由一列，permission 取自 spec §3.3，passed 取自 Task 0 的實測
（docs/reports/evidence/phase-6a/task-0-matrix-probe.txt）。有權限的角色只要不是 401／403，且（passed 不是 None 時）
狀態碼等於 passed；沒有權限的角色必須 403，且資料庫指紋前後相同。
漂移規則：之後的 Task 若改變某個探測請求的回應，在同一個 Task 更新該列的 passed。
"""
import json
import re
import subprocess
import sys
import uuid
from typing import NamedTuple

import pytest
from conftest import ROOT, TEST_PASSWORD_HASH, auth_header, delete_user
from permission_table import EXPECTED, ROLES

ADMIN = "/api/v1/admin"
DENIED_MSG = "您沒有權限進行此操作"
PAGING = {"page": 1, "limit": 20, "lang": "zh-TW"}


class Endpoint(NamedTuple):
    id: str
    method: str
    path: str  # /api/v1/admin 之後；{uuid} 每次送出換成新的 uuid4()
    perm: str
    passed: int | None  # None：實測為 500，只斷言不是 401／403（須同時 p6b=True）
    json: dict | None = None
    params: dict | None = None
    p6b: bool = False
    files: dict | None = None  # multipart 表單欄位（不帶檔案）：{"欄位": (None, "值")}


ENDPOINTS: list[Endpoint] = [
    Endpoint("members.list", "GET", "/members", "member:read", 200),  # Task 5：參數選填，不帶參數 200
    Endpoint("members.detail", "GET", "/members/{uuid}", "member:read", 404, params={"lang": "zh-TW"}),  # 查無此人
    Endpoint("members.search", "GET", "/members/list/{uuid}", "member:read", 404),  # 查無此人
    Endpoint("members.roles", "PATCH", "/members/roles", "role:write", 400, json={}),  # 「使用者」為必填欄位
    Endpoint("members.coupons", "GET", "/members/{uuid}/coupons", "coupon:read", 404),  # 查無此使用者
    Endpoint("members.unbind", "DELETE", "/members/{uuid}/coupons/unbind", "coupon:write", 400, json={}),  # 「coupon_id」為必填欄位
    Endpoint("changeinfo.post", "POST", "/change-info", "changeinfo:write", 400, json={"tour_ids": []}),  # 欄位未填寫正確
    Endpoint("changeinfo.get", "GET", "/change-info", "changeinfo:read", 200, params=PAGING),
    Endpoint("changeinfo.patch", "PATCH", "/change-info", "changeinfo:write", 400, json={}),  # 欄位未填寫正確
    Endpoint("changeinfo.delete", "DELETE", "/change-info", "changeinfo:write", 400, json={"tour_ids": []}),  # 欄位未填寫正確
    Endpoint("orders.refund", "POST", "/orders/{uuid}/refund", "order:refund", 404),  # 查無此訂單項目
    Endpoint("orders.list", "GET", "/orders", "order:read", 200),  # Task 11：參數全選填
    Endpoint("orders.detail", "GET", "/orders/{uuid}", "order:read", 404),  # 查無此訂單項目
    Endpoint("orders.cancel", "POST", "/orders/{uuid}/cancel", "order:cancel", 404),  # Task 12：查無此訂單項目
    Endpoint("product.add", "POST", "/product/add", "product:write", 400, files={"x": (None, "1")}),  # 請提供以下圖片: ...
    Endpoint("product.images", "POST", "/product/images", "product:write", 400, files={"x": (None, "1")}),  # Task 17：請選擇要上傳的圖片
    Endpoint("product.list", "GET", "/product", "product:read", 200, params={"page": 1, "limit": 1}),
    Endpoint("product.detail", "GET", "/product/{uuid}", "product:read", 200),  # 隨機 uuid 仍回 200 查詢成功
    Endpoint("product.status", "PATCH", "/product/status", "product:write", 400, json={}),  # 欄位未填寫正確
    Endpoint("product.patch", "PATCH", "/product/{uuid}", "product:write", 400, json={"tour_product": {}}),  # Task 15：舊欄位名在新 validator 回 400（不支援的欄位），不進 controller
    Endpoint("product.delete", "DELETE", "/product", "product:write", 400, json={}),  # 欄位未填寫正確
    Endpoint("promotions.get", "GET", "/promotions", "promotion:read", 200, params=PAGING),
    Endpoint("promotions.upsert", "POST", "/promotions/upsert", "promotion:write", 400, json={}),  # 「tour_ids」為必填欄位
    Endpoint("promotions.delete", "DELETE", "/promotions", "promotion:write", 400, json={}),  # 「tour_ids」為必填欄位
    Endpoint("coupons.get", "GET", "/coupons", "coupon:read", 400, params=PAGING),  # "page" is not allowed（既有 validator 缺陷，留 P6b）
    Endpoint("coupons.detail", "GET", "/coupons/{uuid}", "coupon:read", 404),  # 查無此優惠卷
    Endpoint("coupons.post", "POST", "/coupons", "coupon:write", 400, json={}),  # 「優惠卷代碼」為必填欄位
    Endpoint("coupons.update", "PATCH", "/coupons/update/{uuid}", "coupon:write", 400, json={}),  # 請至少填寫一個欄位進行更新
    Endpoint("coupons.expiry", "PATCH", "/coupons/expiry", "coupon:write", 400, json={}),  # 「coupon_ids」為必填欄位
    Endpoint("coupons.delete", "DELETE", "/coupons", "coupon:write", 400, json={}),  # 「coupon_ids」為必填欄位
    Endpoint("coupons.assign", "POST", "/coupons/assign", "coupon:write", 400, json={}),  # 「user_ids」為必填欄位
]

FINGERPRINT_TABLES = ('"user"', "tour", "orders", "order_item", "user_coupon", "coupon", "notification", "point_record", "payment")


def db_fingerprint(db) -> str:
    parts = []
    for t in FINGERPRINT_TABLES:
        (h,) = db.execute(
            f"SELECT md5(coalesce(string_agg(x::text, '|' ORDER BY x::text), '')) FROM {t} x"
        ).fetchone()
        parts.append(h)
    return "".join(parts)


@pytest.fixture(scope="module")
def role_users(db):
    users = {}
    for role in ROLES:
        email = f"p0-{role.replace('_', '')}-{uuid.uuid4().hex[:8]}@example.com"
        (user_id,) = db.execute(
            'INSERT INTO "user" (name, email, role, password, preference1, preference2, preference3) '
            "VALUES (%s, %s, %s, %s, 1, 2, 3) RETURNING user_id",
            ("P0 測試", email, role, TEST_PASSWORD_HASH),
        ).fetchone()
        db.execute(
            "INSERT INTO user_level (user_id, level, name, badge_url, travel_point) "
            "VALUES (%s, 'Level 1', '初心旅人', 'https://example.com/badges/level1.png', 0)",
            (user_id,),
        )
        users[role] = {"user_id": str(user_id), "email": email, "role": role}
    yield users
    for u in users.values():
        delete_user(db, u["user_id"])


def _send(api, ep: Endpoint, headers=None):
    path = re.sub(r"\{uuid\}", lambda _m: str(uuid.uuid4()), ep.path)
    kwargs = {}
    if ep.json is not None:
        kwargs["json"] = ep.json
    if ep.params is not None:
        kwargs["params"] = ep.params
    if ep.files is not None:
        kwargs["files"] = ep.files
    return api.request(ep.method, f"{ADMIN}{path}", headers=headers, **kwargs)


@pytest.mark.parametrize("ep", ENDPOINTS, ids=lambda e: e.id)
@pytest.mark.parametrize("role", ROLES)
def test_matrix(api, db, role_users, ep, role, record_property):
    before = db_fingerprint(db)
    r = _send(api, ep, auth_header(role_users[role]))
    record_property("status", r.status_code)
    if ep.files is not None:
        assert r.request.headers["Content-Type"].startswith("multipart/form-data"), r.request.headers["Content-Type"]
    if ep.perm in EXPECTED[role]:
        assert r.status_code not in (401, 403), (r.status_code, r.text)
        if ep.passed is None:
            assert ep.p6b, "passed=None 的列必須 p6b=True"
        else:
            assert r.status_code == ep.passed, (r.status_code, r.text)
    else:
        assert r.status_code == 403, (r.status_code, r.text)
        assert r.json()["message"] == DENIED_MSG
        assert db_fingerprint(db) == before


@pytest.mark.parametrize("ep", ENDPOINTS, ids=lambda e: e.id)
def test_matrix_requires_token(api, ep):
    r = _send(api, ep)
    assert r.status_code == 401, r.text
    assert r.json()["message"] == "請先登入"


ROUTES_JS = r"""
const mounts = [['', './src/routes/admin'], ['/product', './src/routes/product_admin'],
  ['/promotions', './src/routes/promotions'], ['/coupons', './src/routes/coupons']];
const out = [];
for (const [prefix, file] of mounts) {
  const router = require(file);
  for (const layer of router.stack) {
    if (!layer.route) continue;
    for (const m of Object.keys(layer.route.methods)) {
      const perms = layer.route.stack.flatMap((h) => h.handle.perms || []);
      out.push([m.toUpperCase(), prefix + (layer.route.path === '/' ? '' : layer.route.path), perms]);
    }
  }
}
process.stdout.write('ROUTES' + JSON.stringify(out) + '\n', () => process.exit(0));
"""


def test_matrix_covers_every_admin_route():
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", "backend", "node", "-e", ROUTES_JS],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    line = next(l for l in proc.stdout.splitlines() if l.startswith("ROUTES"))
    raw = json.loads(line[len("ROUTES"):])
    routes = {(m, re.sub(r":\w+", "{uuid}", p)) for m, p, _ in raw}
    matrix = {(e.method, e.path) for e in ENDPOINTS}
    assert len(matrix) == len(ENDPOINTS), "ENDPOINTS 有重複的 (方法, 路徑)"
    assert routes == matrix, (sorted(routes - matrix), sorted(matrix - routes))

    # 路由實際掛的權限字串（requirePermission 掛在 middleware 上的 perms）要和 ENDPOINTS 的 perm 一致
    no_guard = [(m, p) for m, p, perms in raw if not perms]
    assert not no_guard, f"這些路由找不到帶 perms 的 requirePermission 守衛：{no_guard}"
    expected = {(e.method, e.path): {e.perm} for e in ENDPOINTS}
    actual = {(m, re.sub(r":\w+", "{uuid}", p)): set(perms) for m, p, perms in raw}
    wrong = {k: (sorted(actual[k]), sorted(expected[k])) for k in expected if actual[k] != expected[k]}
    assert not wrong, f"路由權限與 ENDPOINTS 不符（實際, 預期）：{wrong}"


EMPTY_PERMS_JS = r"""
const requirePermission = require('./src/middlewares/requirePermission');
let msg = null;
try { requirePermission(); } catch (e) { msg = e.message; }
process.stdout.write('THROWN' + JSON.stringify(msg) + '\n', () => process.exit(0));
"""


def test_require_permission_without_perms_throws_at_startup():
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", "backend", "node", "-e", EMPTY_PERMS_JS],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    line = next(l for l in proc.stdout.splitlines() if l.startswith("THROWN"))
    assert json.loads(line[len("THROWN"):]) == "requirePermission 至少需要一個權限"


# ---- 上傳守衛要在 multer 之前

BIG_PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * (6 * 1024 * 1024)
UPLOAD_ROOT = "/usr/backend/uploads/products"  # 本機儲存第一次上傳才 mkdir -p（storage/local.js），乾淨環境沒有這個目錄
NO_DIR = "__NO_UPLOAD_DIR__"
# 目錄不存在 → 印出 NO_DIR 並成功結束；目錄存在 → find 的結束碼就是指令的結束碼（find 出錯會讓測試失敗）
LIST_UPLOADS = f"if [ -d {UPLOAD_ROOT} ]; then find {UPLOAD_ROOT} -type f; else echo {NO_DIR}; fi"


def _assert_listing_ok(returncode: int, stderr: str) -> None:
    """只擋 find 自己的錯誤；docker compose CLI 的警告（stderr 其他行）不算。"""
    assert returncode == 0, stderr
    find_errors = [l for l in stderr.splitlines() if l.startswith("find:")]
    assert not find_errors, find_errors


def _uploaded_files() -> list[str]:
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", "backend", "sh", "-c", LIST_UPLOADS],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    _assert_listing_ok(proc.returncode, proc.stderr)
    return sorted(proc.stdout.splitlines())


def test_upload_listing_ignores_compose_warnings_but_not_find_errors():
    _assert_listing_ok(0, "time=... level=warning msg=\"the attribute `version` is obsolete\"\n")
    with pytest.raises(AssertionError):
        _assert_listing_ok(0, "find: '/usr/backend/uploads/products': Permission denied\n")
    with pytest.raises(AssertionError):
        _assert_listing_ok(1, "")


def test_upload_listing_does_not_swallow_find_errors(monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "LIST_UPLOADS", "find /nonexistent_dir -type f")
    with pytest.raises(AssertionError):
        _uploaded_files()


UPLOAD_GUARD_FILES = {
    "/product/add": [
        ("product_cover_image", ("a.txt", b"not an image", "text/plain")),
        ("product_img1", ("big.png", BIG_PNG, "image/png")),
    ],
    "/product/images": [
        ("images", ("a.txt", b"not an image", "text/plain")),
        ("images", ("big.png", BIG_PNG, "image/png")),
    ],
}


@pytest.mark.parametrize("path", list(UPLOAD_GUARD_FILES))
def test_upload_guard_runs_before_multer(api, role_users, path):
    before = _uploaded_files()
    files = UPLOAD_GUARD_FILES[path]
    r = api.post(f"{ADMIN}{path}", headers=auth_header(role_users["marketing"]), files=files)
    assert r.status_code == 403, r.text
    assert r.json()["message"] == DENIED_MSG
    assert _uploaded_files() == before


# ---- 工作人員角色不能用會員端 API

@pytest.mark.parametrize("role", ["product_manager", "marketing", "support"])
@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/api/v1/user/userinfo/info"),
        ("PATCH", "/api/v1/user/userinfo/info"),
        ("PATCH", "/api/v1/user/userinfo/avatar"),
        ("GET", "/api/v1/user/userinfo/pointslevel"),
        ("GET", "/api/v1/user/orders"),
        ("GET", "/api/v1/user/trade/cart/list"),
    ],
)
def test_staff_roles_rejected_by_member_apis(api, role_users, role, method, path):
    r = api.request(method, path, headers=auth_header(role_users[role]))
    assert r.status_code == 403, r.text
    assert r.json()["message"] == DENIED_MSG


# ---- S1：沒有權限的角色送「有權限就會成功」的有效請求，資料不變

CASE_PERM = {
    "members.roles": "role:write",
    "orders.refund": "order:refund",
    "orders.cancel": "order:cancel",
    "product.delete": "product:write",
    "product.status": "product:write",
}
S1_PARAMS = [(c, r) for c, p in CASE_PERM.items() for r in ROLES if p not in EXPECTED[r]]


@pytest.mark.parametrize("case, role", S1_PARAMS, ids=[f"{r}-{c}" for c, r in S1_PARAMS])
def test_denied_valid_request_changes_nothing(api, db, role_users, make_user, make_tour, make_order, case, role):
    headers = auth_header(role_users[role])
    if case == "members.roles":
        target = make_user()
        r = api.patch(f"{ADMIN}/members/roles", headers=headers, json={"user_ids": [target["user_id"]], "role": "admin"})
        check = lambda: db.execute('SELECT role FROM "user" WHERE user_id = %s', (target["user_id"],)).fetchone()[0]
        expected = "User"
    elif case == "orders.refund":
        tour = make_tour()
        order = make_order(make_user(), tour["tour_id"], payment_status=1)
        r = api.post(f"{ADMIN}/orders/{order['order_id']}/refund", headers=headers)
        check = lambda: db.execute(
            "SELECT payment_status FROM order_item WHERE order_item_id = %s", (order["order_item_id"],)
        ).fetchone()[0]
        expected = 1
    elif case == "orders.cancel":
        tour = make_tour()
        order = make_order(make_user(), tour["tour_id"], payment_status=0)
        r = api.post(f"{ADMIN}/orders/{order['order_id']}/cancel", headers=headers)
        check = lambda: db.execute(
            "SELECT payment_status FROM order_item WHERE order_item_id = %s", (order["order_item_id"],)
        ).fetchone()[0]
        expected = 0
    elif case == "product.delete":
        tour = make_tour(with_detail=False)
        r = api.delete(f"{ADMIN}/product", headers=headers, json={"tour_ids": [tour["tour_id"]]})
        check = lambda: db.execute("SELECT count(*) FROM tour WHERE tour_id = %s", (tour["tour_id"],)).fetchone()[0]
        expected = 1
    elif case == "product.status":
        tour = make_tour(status=1)
        r = api.patch(
            f"{ADMIN}/product/status", headers=headers, json={"tour_ids": [tour["tour_id"]], "tour_status": "2"}
        )
        check = lambda: db.execute("SELECT status FROM tour WHERE tour_id = %s", (tour["tour_id"],)).fetchone()[0]
        expected = 1
    else:
        raise AssertionError(case)
    assert r.status_code == 403, r.text
    assert r.json()["message"] == DENIED_MSG
    assert check() == expected


# ---- Review Focus 5：降級後舊 token 立刻失去權限

def test_demoted_support_old_token_refund_is_403(api, db, make_user):
    support = make_user(role="support")
    headers = auth_header(support)
    url = f"{ADMIN}/orders/{uuid.uuid4()}/refund"
    assert api.post(url, headers=headers).status_code == 404
    db.execute('UPDATE "user" SET role = %s WHERE user_id = %s', ("User", support["user_id"]))
    r = api.post(url, headers=headers)
    assert r.status_code == 403, r.text
    assert r.json()["message"] == DENIED_MSG
