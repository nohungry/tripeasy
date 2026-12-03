"""P4 Task 10 fix round 3：Joi 訊息全面掃描（容器內）、原始碼掃描、六類 HTTP 洩漏。"""
import json
import re
import subprocess
import uuid
from pathlib import Path

import pytest
from conftest import CART_API, CHECKOUT_API, DISCOUNT_API, auth_header

ROOT = Path(__file__).resolve().parents[1]
FALLBACK = "輸入的資料格式不正確"

SWEEP_JS = r"""
const b = process.cwd() + '/src/utils/Validator/';
const cart = require(b + 'cart_Validator.js'), disc = require(b + 'discounts_Validatior.js');
const co = require(b + 'checkout_Vaildator.js'), prod = require(b + 'product_Validator.js');
const np = require(process.cwd() + '/src/middlewares/newebpay/index.js');
const ui = require(b + 'userInfo_Validator.js'), up = require(b + 'userprofile_Validator.js');
const au = require(b + 'automation_Validator.js'), col = require(b + 'collection_Validator.js');
const adm = require(b + 'admin_Validator.js'), ao = require(b + 'adminOrders_Validator.js');
const pg = require(b + 'paging_Validator.js'), ord = require(b + 'orders_Validator.js'), pur = require(b + 'purchases_Validator.js');
let userMessage = null;
try { userMessage = require(b + 'joiMessage.js').userMessage; } catch (e) {}
const real = typeof userMessage === 'function';
if (!real) userMessage = (err) => err.details[0].message;
const F = { start_date: '2099-01-01', end_date: '2099-01-02' };
const U = { name: '王小明', email: 'a@b.co', address: '台北市', phone_number: '0912345678' };
const uuid = '7b0e5b2e-3c1f-4c59-9d0a-0d3f5f1f2a11';
const bodyVals = [null, [], {}, true, '', 1e30, -1e30, '1e30', 'x', 1.5, 0, -1, '9007199254740993', 5, '5', 1e-30, '0x10', ' ', 'Infinity', '-0', [1], { a: 1 }, Infinity, -Infinity, NaN];
const queryVals = ['', '1e30', '-1e30', 'x', '1.5', '0', '-1', '9007199254740993', '5', ['1', '2'], { a: '1' }, ' ', 'Infinity', '1e-30', '0x10', '1e400', '\u0000', 'a\u0000b', '\u007f'];
const UPD = { product_type: 'tourgroup', product_item: 'food', product_name: '行程', product_slogan: '標語', product_description: '描述', product_notice: '注意', product_price: 100, product_days: 3, product_start_date: '2099-01-01', product_end_date: '2099-01-05', product_country: '日本', product_region: '東京', product_address: '地址', product_google_map_url: 'https://maps.example.com/x', product_calendar_url: 'https://cal.example.com/x', product_preference1: 1, product_preference2: 2, product_preference3: 3, product_cover_image: 'https://img.example.com/c.jpg', product_img1: 'https://img.example.com/1.jpg', product_img2: 'https://img.example.com/2.jpg', product_img3: 'https://img.example.com/3.jpg', product_img4: 'https://img.example.com/4.jpg', product_img5: 'https://img.example.com/5.jpg', product_img6: 'https://img.example.com/6.jpg', product_img1_desc: 'a', product_img2_desc: 'a', product_img3_desc: 'a', product_img4_desc: 'a', product_img5_desc: 'a', product_img6_desc: 'a', product_restaurant: { reservation_limit: 4, website_info: '介紹', website_url: 'https://r.example.com', business_hours_list: [{ week: 'Monday', business_hours: '11:00~14:00, 17:00~21:00' }], menu_items: [{ name: '菜', price: 10, description: '' }] }, product_hotel: { facility_desc: 'a', rooms: [{ hotel_room_id: uuid, title: '房', capacity: 2, room_count: 1, image: 'https://img.example.com/r.jpg', image_desc: 'a' }] }, product_detail: { feature_img1: 'https://img.example.com/f1.jpg', feature_desc1: 'a', feature_img2: 'https://img.example.com/f2.jpg', feature_desc2: 'a', feature_img3: 'https://img.example.com/f3.jpg', feature_desc3: 'a', itinerary: 'x' } };
const OVERLONG = ['長'.repeat(300), 'https://x.example.com/' + 'a'.repeat(300)];
const targets = [
 ['cart.base travel', cart.baseSchema, { type: 'tourgroup', item: 'travel', people: 1, options: { ...F } }, bodyVals, ['type', 'item', 'people', 'options', 'options.start_date', 'options.end_date']],
 ['cart.base hotel', cart.baseSchema, { type: 'backpacker', item: 'hotel', people: 1, options: { ...F, room_type: 'a' } }, bodyVals, ['options.room_type', 'options.start_date', 'options.end_date', 'options']],
 ['cart.base food', cart.baseSchema, { type: 'backpacker', item: 'food', people: 1, options: { start_date: '2099-01-01T10:00' } }, bodyVals, ['options.start_date', 'options']],
 ['cart.params', cart.paramsSchema, { tour_id: uuid }, queryVals, ['tour_id']],
 ['cart.cartID', cart.cartIDSchema, { cart_item_id: uuid }, queryVals, ['cart_item_id']],
 ['cart.common(query)', cart.commonSchema, {}, queryVals, ['page', 'limit', 'lang']],
 ['disc.base point', disc.baseschema, { type: 'point', discount: { point: 5 } }, bodyVals, ['type', 'discount', 'discount.point', 'discount.coupon']],
 ['disc.base coupon', disc.baseschema, { type: 'coupon', discount: { coupon: 'ABC123' } }, bodyVals, ['type', 'discount', 'discount.point', 'discount.coupon']],
 ['disc.orderID', disc.orderIDSchema, { order_id: uuid }, queryVals, ['order_id']],
 ['co.cartID', co.cartIDSchema, { cart_id: uuid }, queryVals, ['cart_id']],
 ['co.orderID', co.orderIDSchema, { order_id: uuid }, queryVals, ['order_id']],
 ['co.post atm', co.postSchema, { user: { ...U }, payment_method: 'atm', discount: { type: 'point', used_point: 1 }, agree_terms: true }, bodyVals, ['user', 'user.name', 'user.email', 'user.address', 'user.phone_number', 'payment_method', 'installment', 'discount', 'discount.type', 'discount.coupon_id', 'discount.used_point', 'agree_terms']],
 ['co.post cc+coupon', co.postSchema, { user: { ...U }, payment_method: 'credit_card', installment: 3, discount: { type: 'coupon', coupon_id: uuid } }, bodyVals, ['installment', 'discount.coupon_id', 'discount.used_point', 'discount.type', 'payment_method']],
 ['userInfo.register', ui.registerSchema, { name: '王小明', email: 'a@b.co', password: 'Abcdefg1', preference: ['a', 'b', 'c'] }, bodyVals, ['name', 'email', 'password', 'preference']],
 ['userprofile.update', up.updateProfile_schema, { name: '王小明', preference: ['a', 'b', 'c'] }, bodyVals, ['name', 'preference']],
 ['paging', pg.pagingSchema, {}, queryVals, ['page', 'limit', 'lang']],
 ['points.paging', pg.pagingSchema, {}, queryVals, ['page', 'limit', 'lang']],
 ['orders.orderID', ord.orderIDSchema, { order_id: uuid }, queryVals, ['order_id']],
 ['purchases.param', pur.paramSchema, { order_item_id: uuid }, queryVals, ['order_item_id']],
 ['purchases.query', pur.querySchema, {}, queryVals, ['lang']],
 ['automation.early', au.early_schema, { notifi_settings_enabled: true }, bodyVals, ['notifi_settings_enabled']],
 ['automation.price', au.price_schema, { price_tracking_enabled: true, country: 'Japan', region: 'Tokyo', max_price: 30000 }, bodyVals, ['price_tracking_enabled', 'country', 'region', 'max_price']],
 ['collection.list', col.listSchema, {}, queryVals, ['lang']],
 ['collection.tourID', col.tourIDSchema, { tour_id: uuid }, queryVals, ['tour_id']],
 ['collection.favoriteID', col.favoriteIDSchema, { favorite_id: uuid }, queryVals, ['favorite_id']],
 ['np.payment', np.paymentSchema, { order_id: uuid }, bodyVals, ['order_id']],
 ['admin.userinfo', adm.userinfoSchema, { keyword: 'abc', role: 'admin' }, queryVals, ['keyword', 'role', 'page', 'limit', 'lang']],
 ['adminOrders.list', ao.adminOrderListSchema, { payment_status: '0,1', keyword: 'abc', date_from: '2026-01-01', date_to: '2026-01-31' }, queryVals, ['payment_status', 'keyword', 'date_from', 'date_to', 'page', 'limit', 'lang']],
 ['prod.getTourSearch', prod.getTourSearch, { status: '1', country: '日本', region: '東京', create_date: '2026-01-01', keyword: 'abc' }, queryVals, ['status', 'country', 'region', 'create_date', 'keyword', 'page', 'limit', 'lang']],
 ['prod.updateProduct', prod.updateProductSchema, UPD, bodyVals.concat(OVERLONG), ['product_type', 'product_item', 'product_name', 'product_slogan', 'product_description', 'product_notice', 'product_price', 'product_days', 'product_start_date', 'product_end_date', 'product_country', 'product_region', 'product_address', 'product_google_map_url', 'product_calendar_url', 'product_preference1', 'product_cover_image', 'product_img1', 'product_img1_desc', 'product_restaurant', 'product_restaurant.reservation_limit', 'product_restaurant.website_info', 'product_restaurant.website_url', 'product_restaurant.business_hours_list', 'product_restaurant.menu_items', 'product_hotel', 'product_hotel.facility_desc', 'product_hotel.rooms', 'product_detail', 'product_detail.feature_img1', 'product_detail.feature_desc1', 'product_detail.itinerary', 'product_status', 'product_hotel.rooms.0', 'product_hotel.rooms.0.hotel_room_id', 'product_hotel.rooms.0.title', 'product_hotel.rooms.0.capacity', 'product_hotel.rooms.0.room_count', 'product_hotel.rooms.0.image', 'product_hotel.rooms.0.image_desc', 'product_hotel.rooms.0.zqfoo', 'product_restaurant.menu_items.0', 'product_restaurant.menu_items.0.name', 'product_restaurant.menu_items.0.price', 'product_restaurant.menu_items.0.description', 'product_restaurant.business_hours_list.0', 'product_restaurant.business_hours_list.0.week', 'product_restaurant.business_hours_list.0.business_hours', 'product_detail.feature_desc2', 'product_detail.feature_desc3', 'product_preference2', 'product_preference3', 'product_img2_desc']],
 ['prod.updateProduct travel', prod.updateProductSchema, { ...UPD, product_item: 'travel' }, bodyVals, ['product_days', 'product_item', 'product_type']],
 ['prod.deleteProduct', prod.delete_tourProduct, { tour_ids: [uuid] }, bodyVals, ['tour_ids']],
 ['admin.userPurview', adm.userPurviewSchema, { user_ids: [uuid], role: 'admin' }, bodyVals, ['user_ids', 'role']],
 ['prod.query(search)', prod.queryschema, { page: '1', limit: '10', sort_by: 'date', order: 'asc', lang: 'zh-TW' }, queryVals, ['type', 'item', 'tag', 'country', 'region', 'min_price', 'max_price', 'start_date', 'end_date', 'keyword', 'duration', 'page', 'limit', 'sort_by', 'order', 'lang']],
];
const clone = (o) => JSON.parse(JSON.stringify(o));
function set(o, p, v, del) {
  const ks = p.split('.'); let c = o;
  for (let i = 0; i < ks.length - 1; i++) { if (typeof c[ks[i]] !== 'object' || c[ks[i]] === null) c[ks[i]] = {}; c = c[ks[i]]; }
  if (del) delete c[ks.at(-1)]; else c[ks.at(-1)] = v;
}
const leaks = []; let n = 0, errors = 0;
for (const [label, schema, valid, vals, paths] of targets) {
  const names = new Set(['zqfoo']);
  const collect = (o) => { if (Array.isArray(o)) return; for (const k of Object.keys(o)) { names.add(k); if (o[k] && typeof o[k] === 'object') collect(o[k]); } };
  collect(valid); paths.forEach((p) => p.split('.').forEach((s) => { if (!/^\d+$/.test(s)) names.add(s); }));
  const run = (input, desc) => {
    n++;
    const r = schema.validate(input);
    if (!r.error) return;
    errors++;
    let m;
    try { m = userMessage(r.error); } catch (e) { leaks.push([label, desc, 'THROW ' + e.message]); return; }
    if (typeof m !== 'string' || m === '' || m.includes('"') || [...names].some((k) => m.includes(k))) leaks.push([label, desc, m]);
  };
  const r0 = schema.validate(clone(valid)); if (r0.error) leaks.push([label, 'BASE INVALID', r0.error.details[0].message]);
  for (const p of paths) {
    { const o = clone(valid); set(o, p, 0, true); run(o, p + ' <missing>'); }
    for (const v of vals) { const o = clone(valid); set(o, p, v); run(o, p + '=' + String(v)); }
  }
  { const o = clone(valid); o.zqfoo = '1'; run(o, 'root zqfoo'); }
  for (const k of Object.keys(valid)) if (valid[k] && typeof valid[k] === 'object') { const o = clone(valid); o[k].zqfoo = 1; run(o, k + '.zqfoo'); }
  for (const v of [null, [], 'x', 5, true, undefined]) run(v, 'ROOT=' + String(v));
}
console.log('SWEEP' + JSON.stringify({ real, cases: n, errors, leaks }));
"""


def test_hostile_matrix_has_no_joi_default_leaks():
    proc = subprocess.run(
        ["docker", "compose", "exec", "-T", "backend", "node", "-e", SWEEP_JS],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    line = next(l for l in proc.stdout.splitlines() if l.startswith("SWEEP"))
    result = json.loads(line[len("SWEEP"):])
    assert result["cases"] >= 1400, result["cases"]
    assert result["errors"] >= 1000, result["errors"]
    assert result["leaks"] == [], (result["real"], len(result["leaks"]), result["leaks"][:10])
    assert result["real"], "backend/src/utils/Validator/joiMessage.js 的 userMessage 不存在"


# ---- 原始碼掃描：不得在 userMessage 以外讀取 Joi error 的 message／details ----
BACKEND = ROOT / "backend" / "src" / "middlewares"
SCAN_FILES = [BACKEND / "cart" / "index.js", BACKEND / "discounts" / "index.js", BACKEND / "checkout" / "index.js"]


def _search_handler_source() -> str:
    src = (BACKEND / "product" / "index.js").read_text(encoding="utf-8")
    start = src.index("async function get_tourData(")
    end = src.index("async function get_tourDetail(")
    return src[start:end]


def _handler_source(path: str, name: str) -> str:
    src = (BACKEND / path / "index.js").read_text(encoding="utf-8")
    start = src.index(f"async function {name}(")
    nxt = src.find("\nasync function ", start + 1)
    nxt2 = src.find("\nconst upload", start + 1)
    ends = [e for e in (nxt, nxt2) if e != -1]
    return src[start : min(ends)] if ends else src[start:]


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


@pytest.mark.parametrize("name", ["cart", "discounts", "checkout", "newebpay", "product.get_tourData", "userinfo.postuserSignup", "userProfile.patchuserprofileData", "orders", "purchases", "points", "automation", "collection", "admin.patchUserPurview", "admin.getUserinfo", "admin.getAdminOrders", "admin.getAdminOrder", "admin.postCancelOrder", "product.get_tourSearch", "product.patch_admin_tourDetail", "product.delete_tourProduct"])
def test_middlewares_read_joi_errors_only_through_user_message(name):
    if name == "product.get_tourData":
        src = _search_handler_source()
    elif name == "userinfo.postuserSignup":
        src = _handler_source("userinfo", "postuserSignup")
    elif name == "userProfile.patchuserprofileData":
        src = _handler_source("userProfile", "patchuserprofileData")
    elif name == "admin.patchUserPurview":
        src = _handler_source("admin", "patchUserPurview")
    elif name == "admin.getUserinfo":
        src = _handler_source("admin", "getUserinfo")
    elif name == "product.get_tourSearch":
        src = _handler_source("product", "get_tourSearch")
    elif name == "product.patch_admin_tourDetail":
        src = _handler_source("product", "patch_admin_tourDetail")
    elif name == "product.delete_tourProduct":
        src = _handler_source("product", "delete_tourProduct")
    elif name in ("admin.getAdminOrders", "admin.getAdminOrder", "admin.postCancelOrder"):
        src = _handler_source("admin", name.split(".")[1])
    else:
        src = (BACKEND / name / "index.js").read_text(encoding="utf-8")
    src = _strip_comments(src)
    assert not re.search(r"\bdetails\b|\.message\b", src), "不得直接讀取 Joi error 的 details／message"
    assert "userMessage(" in src


# ---- HTTP：六類洩漏 ----
USER = {"name": "王小明", "email": "a@b.co", "address": "台北市", "phone_number": "0912345678"}


def _raw(api, method, url, user, raw_body):
    headers = {**auth_header(user), "Content-Type": "application/json"}
    return api.request(method, url, data=raw_body.encode(), headers=headers, timeout=5)


def _preview(api, user, body):
    return api.patch(f"{CHECKOUT_API}/preview/{uuid.uuid4()}", json=body, headers=auth_header(user), timeout=5)


def _assert_fallback(r):
    assert r.status_code == 400, r.text
    assert r.json()["message"] == FALLBACK
    assert '"' not in r.json()["message"]


def test_http_installment_unsafe_string(api, make_user):
    _assert_fallback(_preview(api, make_user(), {"user": USER, "payment_method": "credit_card", "installment": "9007199254740993"}))


def test_http_json_1e400_cart_people(api, make_user):
    body = '{"type":"tourgroup","item":"travel","people":1e400,"options":{"start_date":"2099-01-01","end_date":"2099-01-02"}}'
    _assert_fallback(_raw(api, "POST", f"{CART_API}/{uuid.uuid4()}", make_user(), body))


def test_http_json_1e400_discount_point(api, make_user):
    body = '{"type":"point","discount":{"point":1e400}}'
    _assert_fallback(_raw(api, "POST", f"{DISCOUNT_API}/{uuid.uuid4()}", make_user(), body))


def test_http_json_1e400_checkout_used_point(api, make_user):
    body = json.dumps({"user": USER, "payment_method": "atm"})[:-1] + ',"discount":{"type":"point","used_point":1e400}}'
    _assert_fallback(_raw(api, "PATCH", f"{CHECKOUT_API}/preview/{uuid.uuid4()}", make_user(), body))


def test_http_checkout_empty_coupon_id(api, make_user):
    _assert_fallback(_preview(api, make_user(), {"user": USER, "payment_method": "atm", "discount": {"type": "coupon", "coupon_id": ""}}))


@pytest.mark.parametrize(
    "body",
    [
        {"user": USER, "payment_method": "atm", "foo": 1},
        {"user": {**USER, "foo": 1}, "payment_method": "atm"},
        {"user": USER, "payment_method": "atm", "discount": {"type": "point", "foo": 1}},
        [],
    ],
    ids=["root-unknown", "user-unknown", "discount-unknown", "root-array"],
)
def test_http_checkout_unknown_keys_and_array_root(api, make_user, body):
    _assert_fallback(_preview(api, make_user(), body))


def test_http_search_unknown_query_key(api):
    r = api.get("/api/v1/user/product/search", params={"foo": 1, "page": 1, "limit": 10, "sort_by": "date", "order": "asc", "lang": "zh-TW"})
    _assert_fallback(r)
