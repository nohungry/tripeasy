# P6a 後台核心 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> 狀態：**已核准（2026-11-27 使用者核准）**，「計畫階段發現」P1–P8 已由主對話裁決（見該節「裁決」欄），改到 spec 的部分寫在 spec §13。使用者已核准，開工。
>
> **⛔ 需要使用者執行 `docker compose down -v` 的時點只有兩次**：Task 8（seed 來源一次改完：工作人員帳號＋無折扣 NULL）與 Task 19（乾淨環境驗證）。Task 10 只加 V8 與改程式寫入點，不需 `down -v`。

**Goal:** 不同職務的工作人員可以從獨立的後台實際操作商品、訂單（列表、退款、取消）、會員與角色；權限以一張寫死的「角色 × 權限」對照表為準，後端守衛、前端選單、矩陣測試三者一致；修掉商品後台 API 的既有錯誤，並收掉 P5 附錄 B 中屬於 P6a 的項目；最後寫 P6a 報告。

**Architecture:** 後端新增 `utils/permissions.js`（角色與權限的單一來源）與 `middlewares/requirePermission.js`，所有 `/api/v1/admin/*` 路由的 `authRole('admin')` 原地換成 `requirePermission(...)`。DB 以 `V7` 加角色 CHECK、`V8` 把無折扣統一成 NULL。交易性規則放共用函式：`utils/roles.js::changeRoles`（換角色、admin 不歸零）、`utils/trade.js::cancelOrder`（會員與後台共用）、`controllers/product.js` 的刪除與編輯改成單一交易。前端新增 `layouts/AdminLayout.vue` 與 `/admin/manage/*` 的商品、訂單、會員頁，守衛與選單讀 `login/status` 回傳的 `permissions`。

**Tech Stack:** Express 4.21 + raw `pg` + Joi 17 + multer、PostgreSQL 15、Flyway 10.20.1、Vue 3 + vue-router（hash）+ axios + Bootstrap 5 + bootstrap-icons + sweetalert2、Python 3.13 / uv / pytest 8.3.3 / requests / psycopg 3.2.3 / pytest-playwright 0.5.2。**不新增任何套件。**

**Spec:** `docs/superpowers/specs/2026-11-27-p6a-admin-core-design.md`（以下稱「spec」）；上位 `docs/superpowers/specs/2026-10-15-tripeasy-rebuild-design.md`（「總 spec」）。契約 `docs/db-contract.md`（「契約」）。上鎖順序 `docs/lock-order.md`。前一階段 `docs/reports/phase-5.md`（「P5 報告」）附錄 B。

**Repo 結構**：總覽 repo（本 repo）根目錄下 `backend/`、`frontend/` 是兩個獨立的 git repo；測試在總覽的 `tests/`（API／DB）與 `e2e/`（Playwright），seed 在 `db/`，文件在 `docs/`。起草基準：總覽 `1dc9b1d`、backend `2271138`（`main`）、frontend `56c3a54`（`dev`）。本計畫的 `file:line` 以此為準；前面的 Task 改過同一檔案後，以函式名或引用的文字為錨點。

## Global Constraints

1. **分支**：三個 repo 都開 `phase-6a`（總覽與 backend 從 `main`，frontend 從 `dev`）；`refs.env` 改 `BACKEND_REF=phase-6a`、`FRONTEND_REF=phase-6a`（Task 0）。每個 Task 的 Commit 寫明 repo。
2. **不 push、不合併、不打 tag**；由主對話另外詢問使用者。日後推送時 `phase-6a` 同時是分支名與 tag 名，要寫 `refs/heads/phase-6a`（spec §10）。
3. **commit 規則**（總 spec §4.1）：紅燈測試單獨 commit（`test: … 🔴`，總覽），修正另一個 commit（`fix:／feat: … 🟢`，backend 或 frontend；seed 與測試在總覽）。紅燈輸出存 `docs/reports/evidence/phase-6a/task-N-red.txt`（多段 `task-N-red-<主題>.txt`），存檔前 `sed "s#$PWD/##g; s#$PWD#.#g"`，用 `--tb=short`。commit 結尾加 `Co-Authored-By`，寫實際執行的模型。標「回歸測試」者預期一開始就綠，commit 訊息註明。
4. **TDD 例外**：Task 0（查證與探測）、Task 19（乾淨環境）、Task 20（報告）。
5. 只用明確路徑 `git add`；`.claude/`、`.superpowers/` 不 commit。ledger 在 `.superpowers/sdd/2026-11-27-p6a-admin-core/`。
6. 指令在 `/home/nohungry/project/tripeasy` 執行。服務 `docker compose up -d --build`；改 migration 後 `docker compose run --rm flyway`。前端 eslint 一律 `docker compose exec -T frontend npx --no-install eslint <檔案>`（本機沒有安裝套件，P5 報告 §1.10）。
7. **`docker compose down -v` 由使用者執行**；agent 需要時 ⛔ 停下回報（只有 Task 8、19）。
8. **不新增套件**（backend、frontend、Python）。**`.env` 不可修改。**
9. **seed 帳號唯讀**（沿用 P5 GC10）：alice／bob／carol 與本階段新增的三個工作人員帳號不得用於任何寫入（換角色、解除綁定、取消、退款、商品編輯、收藏、購物車、建單、付款）；既有的 seed 登入測試（`tests/test_seed.py`）維持。需要寫入的測試一律 `make_user(role=...)`。本階段沒有例外（P1 裁決：換角色的測試一律用 `make_user(role="admin")`，bob 不動）。
10. **權限只認後端**：每條後台路由的順序固定為 `auth → requirePermission → 上傳（multer）→ validator → controller`（spec §3.2）。會員端 `authRole('User')` 路由不改。
11. **驗證訊息**：新增或修改的 middleware 一律以 `utils/Validator/joiMessage.js::userMessage()` 取訊息，同一個 Task 把它加進 `tests/test_validator_sweep.py` 的 `SWEEP_JS` targets 與 `test_middlewares_read_joi_errors_only_through_user_message` 的 parametrize（沿用 P5 GC14）。訊息不含參數名、不含 ASCII `"`。
12. **應付金額只有一個實作**：`utils/trade.js::computePayable`（P4 GC12），後台訂單列表與詳情的金額也取自它。
13. **上鎖順序**以 `docs/lock-order.md` 為準：新增或修改開交易的路徑，同一個 Task 更新該文件（鎖哪些表、什麼鎖、`file:line`、為什麼無環）。本階段新增四節：換角色、取消訂單、刪除商品、解除綁定（spec §11），另補 §9 購物車一句、`tour` 一節。
14. **列表一次查詢**（spec §4.1、§5.1、§6.4、§8.4）：資料與 `total` 用同一個 SQL 語句，見「共用約定」的 SQL 形狀；排序一律帶主鍵 tie-break。
15. 動到 schema、seed 就同步 `docs/db-contract.md`、`tests/db_contract.py` 與契約測試；契約中本階段碰到的段落順手更新過期行號（spec §8 第 8 點）。
16. 時間比較一律在 DB 用 `now()`；backend `TZ=UTC` 不動。日期篩選以 `Asia/Taipei` 的日曆日為準：`(<欄位> AT TIME ZONE 'Asia/Taipei')::date`。
17. **既有測試的修改**：每一條必須修改的既有測試，在報告 §1 逐條列出（檔名:行號、原斷言、新斷言、理由；spec 反目標）。
18. **測試數以實際執行為準**：passed 數只抄 `pytest`／`scripts/ci.sh` 輸出。
19. **審查**（`~/.claude/CLAUDE.md`）：Task 標「雙審」者 reviewer-opus＋reviewer-fable 平行、互不看結果，由主對話比對；標「單審」者只派 reviewer-opus。有「必須修正」就退回、修完再審。同一錯誤第二次出現先諮詢 advisor。
20. E2E 一律 `wait_until="domcontentloaded"`，不用 `wait_for_timeout`；等 API 用 `page.expect_response`；登入沿用 `e2e/test_trade_flow.py:14` 的 `_login`（`add_init_script` 寫 token）。UI 建立的行程標題一律以 `p3-` 開頭（`tests/conftest.py:299` 的 purge 前綴），測試結束以 `delete_tour` 清除。
21. **併發測試的決定性寫法**（spec §4.2、§5.2、§6.3）：測試自己開 `psycopg.connect(**_db_params())`（非 autocommit）當 holder，**由 holder 扮演競爭的其中一方**（未提交的寫入或 `FOR UPDATE`），API 只送另一方、在 `ThreadPoolExecutor` 背景執行，以 `wait_until_blocked_by` 輪詢 `pg_stat_activity` 確認該請求卡在 holder 的鎖上，再 commit／rollback holder，最後斷言回應；只有一個等待者，不依賴第二個等待者的 `pg_blocking_pids`。只需「不 500、結果一致」的情境用 `threading.Barrier` 多輪（`tests/test_trade_refund.py:190-213`、`tests/test_trade_checkout.py::test_create_order_and_preview_points_concurrently_no_500`）（手法同 `tests/test_product_write.py:134-185`、`tests/test_trade_payment.py:565-603`、`tests/test_member_favorites.py:88-110`）。不用固定秒數等待。

### 共用約定（多個 Task 引用，值不得更改）

| 名稱 | 值 |
|---|---|
| 角色值 | `admin`、`product_manager`、`marketing`、`support`、`User`（spec §2.1）；`STAFF_ROLES` 為前四個 |
| 權限表 | spec §2.2 逐字；14 個權限字串：`product:read`、`product:write`、`changeinfo:read`、`changeinfo:write`、`promotion:read`、`promotion:write`、`coupon:read`、`coupon:write`、`member:read`、`order:read`、`order:refund`、`order:cancel`、`role:write`、`service:reply`；`User` 為空陣列 |
| 403 訊息 | `您沒有權限進行此操作`（沿用 `middlewares/authorizeRoles.js:10`）；401 `請先登入` |
| migration | `backend/migrations/V7__p6a_roles.sql`（約束名 `user_role_check`）；`backend/migrations/V8__p6a_no_discount_null.sql`（P2） |
| 列表回應 | `dbdata = { data: [...], total: number }`，空頁也帶 `data: []` 與實際 `total` |
| 列表 SQL 形狀 | `WITH filtered AS (…) SELECT p.*, t.total FROM (SELECT count(*)::int AS total FROM filtered) t LEFT JOIN LATERAL (SELECT * FROM filtered ORDER BY <排序>, <主鍵> LIMIT $L OFFSET $O) p ON TRUE ORDER BY <同一組排序鍵（加 p. 前綴）>`；外層必須再排一次（LATERAL 內的排序不保證外層順序）；恆回至少一列，`total = rows[0].total`，`data = rows.filter(r => r.<主鍵> !== null)`（`COUNT(*) OVER()` 在超出頁數時沒有列，不用） |
| LIKE 跳脫 | `utils/sqlText.js::escapeLike(s: string) -> string`（把 `\`、`%`、`_` 前加 `\`），SQL 寫 `ILIKE $n ESCAPE '\'` |
| 換角色訊息 | 改自己 400 `不能修改自己的角色`；鎖內發現操作者已不是 admin 403 `您沒有權限進行此操作`；成功 200 `權限修改成功`（沿用）；角色值錯 400 `「角色」不是系統提供的選項`（spec §13 第 1 點：沒有 409 分支） |
| 取消訂單訊息 | 成功 200 `訂單已取消`；查無或非本人 404 `查無此訂單項目`；狀態不符 409 `只有待付款的訂單可以取消`；逾時 409 `訂單已逾時`；付款進行中 409 `付款處理中，請稍後再試` |
| 解除綁定訊息 | 成功 200 `解除綁定成功`（沿用）；已使用或保留中 409 `只能解除未使用的優惠券` |
| 商品訊息 | 上架 200 `上架成功`、下架 200 `下架成功`；編輯 200 `更新成功`；刪除 200 `刪除成功`、被擋 409 `行程已被訂單、購物車、評論或秘境分享引用，請改用下架`；查無 404 `查無此項目`；房型不屬於該飯店 404 `查無此房型`；改既有房型名稱 400 `既有房型的名稱不可修改`；改類型 400 `「大分類」與「小分類」不可修改`；子資料與小分類不符 400 `「小分類」與填寫的內容不符` |
| 圖片上傳 | `POST /api/v1/admin/product/images`，欄位 `images`，最多 10 張、每張 5MB；成功 201 `上傳成功`、`dbdata = [{ url }]`；沒有檔案 400 `請選擇要上傳的圖片`；超過張數 400 `一次最多上傳 10 張圖片`；過大 400 `圖片太大，請小於 5MB`（沿用）；非圖片 400 `只允許上傳圖片格式`（沿用）；格式錯誤（缺 boundary、body 被截斷、multipart 但不是 form-data）400 `上傳資料格式不正確`；儲存 key `products/images/<ISO 時間>-<序號>-<原檔名>`（序號為本次請求從 0 起算的索引，原檔名經 controller 清理、超長截斷） |
| 刪除競爭 | `POST /user/trade/cart/:tour_id` 遇 23503（`cart_item_tour_id_fkey`）→ 404 `查無此旅遊項目`；`POST /user/collection/info/:tour_id` 遇 23503（`favorite_tour_id_fkey`，Task 0 確認名稱）→ 404 `查無此旅遊項目`（沿用該端點既有的「行程不存在」訊息，spec §13 第 5 點） |
| 前端路由 | `/admin/manage/dashboard`（`dashboard`）、`products`（`adminProducts`，`product:read`）、`products/new`（`adminProductNew`，`product:write`）、`products/:tour_id/edit`（`adminProductEdit`，`product:write`）、`orders`（`adminOrders`，`order:read`）、`orders/:order_id`（`adminOrderDetail`，`order:read`）、`members`（`adminMembers`，`member:read`）、`members/:user_id`（`adminMemberDetail`，`member:read`）；`website`、`service` 為 `meta.roles: ['admin']` 且不在選單；`role` 改 redirect 到 `adminMembers` |
| 前端 testid | `admin-menu-<dashboard|products|orders|members>`、`admin-current-role`、`header-admin-link`、`admin-product-row`、`admin-order-row`、`admin-member-row`、`admin-order-detail`、`order-cancel-button` |
| seed 工作人員 | `pm@example.com`（`product_manager`，名稱 `商品管理員`）、`marketing@example.com`（`marketing`，`行銷人員`）、`support@example.com`（`support`，`客服人員`），密碼同 seed（`Tripeasy123`），各一列 `user_level`（`Level 1`／`初心旅人`／`travel_point = 0`） |
| evidence | `docs/reports/evidence/phase-6a/` |

### 權限矩陣端點表（Task 0、2、5、11、12、14、15、17 共用）

`db_fingerprint(db) -> str`（定義在 `tests/test_permission_matrix.py`，Task 0 的暫時探測檔複製同一段）：對 `"user"`、`tour`、`orders`、`order_item`、`user_coupon`、`coupon`、`notification`、`point_record`、`payment` 各取 `md5(coalesce(string_agg(x::text, '|' ORDER BY x::text), ''))` 後串接。探測請求的 `{uuid}` 每次換成新的 `uuid4()`。

| id | 方法 路徑（`/api/v1/admin` 之後） | 權限 | 探測請求 |
|---|---|---|---|
| `members.list` | GET `/members` | `member:read` | `params={"lang":"zh-TW","page":1,"limit":1}` |
| `members.detail` | GET `/members/{uuid}` | `member:read` | `params={"lang":"zh-TW"}` |
| `members.search` | GET `/members/list/{uuid}` | `member:read` | — |
| `members.roles` | PATCH `/members/roles` | `role:write` | `json={}` |
| `members.coupons` | GET `/members/{uuid}/coupons` | `coupon:read` | — |
| `members.unbind` | DELETE `/members/{uuid}/coupons/unbind` | `coupon:write` | `json={}` |
| `changeinfo.post`／`.get`／`.patch`／`.delete` | POST／GET／PATCH／DELETE `/change-info` | write／read／write／write | post／delete 用 `json={"tour_ids": []}`（`json={}` 會 500，Task 0 實測）、patch 用 `json={}`；GET `params=PAGING`（`test_api_smoke.py` 的 `PAGING`） |
| `orders.refund` | POST `/orders/{uuid}/refund` | `order:refund` | — |
| `product.add` | POST `/product/add` | `product:write` | 不帶檔案的 multipart（`files={"x": (None, "1")}`；fix round 1 已更正：`data=` 實際送出的是 urlencoded，不是 multipart） |
| `product.list` | GET `/product` | `product:read` | `params={"page":1,"limit":1}` |
| `product.detail` | GET `/product/{uuid}` | `product:read` | — |
| `product.status` | PATCH `/product/status` | `product:write` | `json={}` |
| `product.patch` | PATCH `/product/{uuid}` | `product:write` | `json={"tour_product": {}}`（備選 `json={}`） |
| `product.delete` | DELETE `/product` | `product:write` | `json={}` |
| `promotions.get`／`.upsert`／`.delete` | GET `/promotions`、POST `/promotions/upsert`、DELETE `/promotions` | read／write／write | GET `params=PAGING`；寫入 `json={}` |
| `coupons.get`／`.detail`／`.post`／`.update`／`.expiry`／`.delete`／`.assign` | GET `/coupons`、GET `/coupons/{uuid}`、POST `/coupons`、PATCH `/coupons/update/{uuid}`、PATCH `/coupons/expiry`、DELETE `/coupons`、POST `/coupons/assign` | read／read／write×5 | GET `params=PAGING`；寫入 `json={}` |

**漂移規則**：之後的 Task 若改變了某個探測請求的回應（例如 Task 5 讓 `members.list` 的參數選填、Task 15 改寫 PATCH 驗證），在**同一個 Task** 更新該列的 `passed` 並在 commit 訊息註明；新端點在自己的 Task 加列。

新端點的列：`orders.list`（GET `/orders`，不帶參數，Task 11）、`orders.detail`（GET `/orders/{uuid}`，Task 11）、`orders.cancel`（POST `/orders/{uuid}/cancel`，Task 12）、`product.images`（POST `/product/images`，不帶檔案的 multipart，須用 `files={"x": (None, "1")}`，不可用 `data=`（urlencoded）；Task 17）；合計 31 支。

## Review Focus

1. **刪除行程與會員端其他寫入撞在一起**：spec 原本只處理購物車；收藏 `POST /user/collection/info/:tour_id` 在刪除提交後 INSERT 會撞 23503 回 500（評論、秘境分享要先買過，有 `order_item` 時刪除一定 409，不會撞）。使用者預期看到「查無此旅遊項目」而不是伺服器錯誤。→ 已裁決要修（spec §13 第 5 點）：Task 16 `test_delete_first_then_favorite_is_404`（同購物車的 holder 寫法）。
2. **後台列表翻到超出最後一頁**：`total` 仍是實際筆數、`data == []`，前端顯示「沒有資料」而不是總數 0。→ Task 5 `test_members_page_past_end_keeps_total`、Task 11 `test_admin_orders_page_past_end_keeps_total`、Task 14 `test_admin_products_page_past_end_keeps_total`。
3. **搜尋關鍵字含 `%`、`_`**：要當成字面字元，不是萬用字元。→ Task 5 `test_members_keyword_percent_is_literal`、Task 11 `test_admin_orders_keyword_underscore_is_literal`、Task 14 `test_list_keyword_percent_is_literal`。
4. **台北午夜前後建立的訂單**：日期篩選以台北日曆日為準，23:30（UTC 15:30）算當天、隔日 00:30（UTC 前一天 16:30）不算。→ Task 11 `test_admin_orders_date_filter_uses_taipei_day`；商品 `create_date` 同規則 → Task 14 `test_admin_products_create_date_uses_taipei_day`。
5. **被降級的工作人員手上的舊畫面**：角色改了之後，他不重新登入、直接按按鈕（例如退款），後端回 403（錯誤框照既有 `tradeRequest` 顯示，不新增前端 403 導向）；重新整理後，選單與路由守衛即依新角色更新。→ Task 2 `test_demoted_support_old_token_refund_is_403`；Task 9 E2E `test_demoted_staff_reload_loses_menu`。

---

## 檔案結構

| 檔案 | 責任 | Task |
|---|---|---|
| `refs.env`、`docs/reports/evidence/phase-6a/task-0-*.txt` | 分支、查證、矩陣探測值 | 0 |
| `backend/src/utils/permissions.js`（新）、`backend/migrations/V7__p6a_roles.sql`（新）、`utils/Validator/admin_Validator.js` | 角色與權限單一來源、角色 CHECK | 1 |
| `tests/permission_table.py`（新，預期表）、`tests/test_permissions.py`（新） | 預期表、CHECK 與 validator 測試 | 1 |
| `backend/src/middlewares/requirePermission.js`（新）、`routes/admin.js`、`routes/product_admin.js`、`routes/promotions.js`、`routes/coupons.js` | 換守衛 | 2 |
| `tests/test_permission_matrix.py`（新） | 權限矩陣 | 2、11、12、17 |
| `backend/src/controllers/userinfo.js` | 登入回傳角色與權限 | 3 |
| `frontend/src/layouts/AdminLayout.vue`（新）、`views/admin/manage/dashboardPage.vue`、`router/index.js`、`stores/userStore.js`、`utils/api.js`、`components/HeaderComponent.vue`、`views/admin/loginPage.vue` | 後台版面與守衛（`api.js` 另見 9、13、18） | 4 |
| `e2e/test_admin_access.py`（新） | 守衛 E2E | 4、13 |
| `backend/src/utils/sqlText.js`（新）、`controllers/admin.js`、`middlewares/admin/index.js` | 會員列表、換角色、解除綁定 | 5、6、7 |
| `backend/src/utils/roles.js`（新） | `changeRoles` | 6 |
| `tests/test_admin_members.py`（新）、`tests/conftest.py`（`wait_until_blocked_by`） | 會員與角色測試 | 5、6、7 |
| `db/seed-build/extra_seed.sql`、`db/seed-build/build_seed.py`、`db/seed/R__seed.sql`（重產）、`tests/test_seed.py` | seed 工作人員、無折扣 NULL（一次改完） | 8 |
| `frontend/src/views/admin/manage/membersPage.vue`、`memberDetailPage.vue`（新） | 後台會員頁 | 9 |
| `e2e/test_admin_members.py`（新） | 會員頁 E2E | 9 |
| `backend/migrations/V8__p6a_no_discount_null.sql`（新）、`controllers/discounts.js:128`、`utils/trade.js:298,344` | 無折扣 NULL | 10 |
| `backend/src/utils/orderRead.js`（新）、`controllers/orders.js`、`routes/admin.js`、`utils/Validator/adminOrders_Validator.js`（新） | 後台訂單 API、會員列表快照 | 11 |
| `tests/test_admin_orders.py`（新） | 後台訂單 API 測試 | 11 |
| `backend/src/utils/trade.js`（`cancelOrder`）、`routes/orders.js`、`controllers/orders.js`、`middlewares/orders/index.js` | 手動取消 | 12 |
| `tests/test_order_cancel.py`（新） | 取消測試 | 12 |
| `frontend/src/views/admin/manage/ordersPage.vue`、`orderDetailPage.vue`（新）、`views/admin/userprofilePage.vue`、`router/index.js` | 後台訂單頁、會員取消、側欄 | 13 |
| `e2e/test_admin_orders.py`（新）、`e2e/test_member_center.py` | 訂單 E2E | 13 |
| `backend/src/controllers/product.js`、`middlewares/product/index.js`、`utils/Validator/product_Validator.js`、`routes/product_admin.js`、`controllers/cart.js` | 商品修正、刪除、上傳、購物車競爭 | 14–17 |
| `tests/test_admin_products.py`（新）、`tests/test_product_delete.py`（新）、`tests/test_product_routes.py`、`tests/test_api_smoke.py` | 商品測試 | 14–17 |
| `frontend/src/views/admin/manage/productsPage.vue`、`productFormPage.vue`（新） | 後台商品頁 | 18 |
| `e2e/test_admin_products.py`（新） | 商品 E2E、P6a 主線 | 18 |
| `docs/reports/phase-6a.md`（新）、`docs/lock-order.md`、`docs/db-contract.md`、`README.md` | 報告與文件 | 6、7、12、14、15、16、20 |

---

### Task 0: 開分支、refs.env、查證讀碼推定、矩陣探測值（雙審：動 CI 設定）

**Files:**
- Modify: `refs.env`
- Create: `docs/reports/evidence/phase-6a/task-0-verify.txt`、`docs/reports/evidence/phase-6a/task-0-matrix-probe.txt`

每一項寫「指令、實際輸出、與預期是否相符」。**任何一項不符，⛔ 停下回報，不得自行調整後續 Task。**

- [ ] **Step 1: 開分支**：`git switch -c phase-6a main`（總覽）；`git -C backend switch -c phase-6a main`；`git -C frontend switch -c phase-6a dev`；`refs.env` 改 `BACKEND_REF=phase-6a`、`FRONTEND_REF=phase-6a`。
- [ ] **Step 2: 版本號**：`ls backend/migrations` 與 `SELECT version, script FROM flyway_schema_history ORDER BY installed_rank`。預期最大 versioned 是 `6`；repeatable 排在 versioned 之後。
- [ ] **Step 3: lock-order 行號**：`docs/lock-order.md` 頂端核對基準是 backend `d3280ce`，HEAD 是 `2271138`（其後只有 `2f19285` 改收藏與 merge）；逐條 `sed -n "<line>p"` 核對文件內每個 `file:line`，不符的記下，Task 20 一併更新。
- [ ] **Step 4: spec 的讀碼推定**（每項附指令與輸出）：
  (a) 所有 `authRole('admin')` 只出現在 `routes/admin.js`（11）、`routes/product_admin.js`（7，其中 `:15` 是註解，實際 6）、`routes/promotions.js`（3）、`routes/coupons.js`（7），且都緊接在 `auth` 之後、在 multer 與 validator 之前（`grep -rn "authRole('admin')" backend/src/routes`，起草時 28 行含 1 行註解）；實際路由 27 支，等於 spec §3.3 既有路由；
  (b) 訂單狀態值 -1～4 與 V1 `:276` 註解相符；
  (c) 註冊不簽發 token（`controllers/userinfo.js::post_user_SignUp` 回應無 `token`）；
  (d) `controllers/product.js` 的 `:1066-1069`、`:1151`、`:1231`、`:1290-1297`、`:1322-1327` 與 spec §6.1 描述相符；`middlewares/product/index.js:17` 是 `files: 15`、`:30-43` 是 10 個欄位；
  (e) 重新 grep 所有 migration 的 FK：`grep -n "REFERENCES" backend/migrations/*.sql`，預期指向 `tour` 的只有 `tour_detail`、`restaurant`、`hotel`、`notification`、`cart_item`、`order_item`、`review`、`hidden_play`、`favorite`（V1 `:120,134,180,214,264,302,342,359,389`），指向 `restaurant` 的是 `restaurant_business`、`restaurant_menu`，指向 `hotel` 的是 `hotel_room`；**沒有任何 FK 指向 `restaurant_menu` 或 `hotel_room`**（spec §6.2 第 3、4 點）；另記錄 `cart_item.room_type`／`order_item.room_type` 以文字比對 `hotel_room.title`（`R__views_functions.sql:538,548`，見發現 P4）；
  (f) FK 約束名：`SELECT conrelid::regclass, conname FROM pg_constraint WHERE conrelid IN ('cart_item'::regclass, 'favorite'::regclass) AND contype = 'f'`，預期含 `cart_item_tour_id_fkey`、`favorite_tour_id_fkey`；`user_coupon` 有 `UNIQUE (user_id, coupon_id)`（V1 `:420`）；
  (g) `SELECT role, count(*) FROM "user" GROUP BY role` 只有 `admin`、`User`；`SELECT discount_type, count(*) FROM orders GROUP BY 1`，記錄 `'none'` 筆數；
  (h) `tour.created_at`、`orders.created_at` 為 `timestamptz`；
  (i) `docker compose exec -T frontend npx --no-install eslint src/utils/api.js` 恰好兩個錯誤（`:218` 未使用的 `parseError`、`:657` `no-useless-catch`）。
- [ ] **Step 5: 矩陣探測值**（spec §12）：對「權限矩陣端點表」的 27 支既有端點，以 `make_user(role="admin")` 的 token 各送一次表中的探測請求：寫一支暫時的 `tests/test_zz_probe_tmp.py`（用 `api`、`db`、`make_user` fixture，`-s` 印出結果），`uv run pytest tests/test_zz_probe_tmp.py -s` 跑完即刪除，`git status --short` 不得出現它，記錄狀態碼與訊息到 `task-0-matrix-probe.txt`；同時比對送出前後的 `db_fingerprint`，必須不變。規則（spec §13 第 8 點）：`passed` 只能是 validator 的 400、查無資料的 404，或唯讀 GET 的 200；**不得把 500 寫成預期值**。實測是 500 時先改用表中的備選探測；仍找不到這種探測請求的端點，`passed = None`、`p6b = True`（該格只斷言不是 401／403），evidence 記錄實測值與原因。這些值就是 Task 2 `ENDPOINTS[*].passed` 的初值。
- [ ] **Step 6: Commit**（總覽）：`git add refs.env docs/reports/evidence/phase-6a/task-0-verify.txt docs/reports/evidence/phase-6a/task-0-matrix-probe.txt`；`chore: refs.env 指向 phase-6a、P6a 讀碼推定查證與矩陣探測值`。

## 第一批：權限

### Task 1: 權限對照表、V7 角色 CHECK、角色驗證（雙審）

**Files:**
- Create: `backend/src/utils/permissions.js`、`backend/migrations/V7__p6a_roles.sql`、`tests/permission_table.py`、`tests/test_permissions.py`
- Modify: `backend/src/utils/Validator/admin_Validator.js:4,61-75`、`middlewares/admin/index.js:62-80`（`patchUserPurview` 改用 `userMessage`）、`tests/test_migrations.py:16`、`tests/test_validator_sweep.py`、`docs/db-contract.md`（`user.role` 的值與 V7 約束）

**Interfaces:**
- Produces（`utils/permissions.js`，CommonJS）：`ROLES: readonly string[]`（spec §2.1 順序）、`STAFF_ROLES: readonly string[]`（`admin, product_manager, marketing, support`）、`PERMISSIONS: Readonly<Record<string, readonly string[]>>`（角色 → 權限陣列，依 spec §2.2 列順序；`User: []`）、`permissionsOf(role: string) -> string[]`（未知角色回 `[]`，回傳新陣列）、`hasAnyPermission(role: string, perms: string[]) -> boolean`。物件與陣列 `Object.freeze`。
- Produces（`tests/permission_table.py`）：`ROLES`、`EXPECTED: dict[str, frozenset[str]]`（照抄 spec §2.2，**不讀後端檔案**）、`ALL_PERMISSIONS: frozenset[str]`（14 個）。
- Produces（validator）：`userPurviewSchema.role` 接受 `ROLES` 與小寫 `'user'`（從 `permissions.js` 取），訊息 `「角色」不是系統提供的選項`；controller 的 `'user' → 'User'` 正規化保留（Task 6 搬進 `changeRoles`）。
- Produces（V7）：開頭 `DO $$` 預檢 `SELECT role, count(*) FROM "user" GROUP BY role`，有清單外的值就 `RAISE EXCEPTION 'V7：user.role 有不在清單內的值：%（P6a spec §3.1）'` 列出；之後 `ALTER TABLE "user" ADD CONSTRAINT user_role_check CHECK (role IN ('admin','product_manager','marketing','support','User'))`。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_permissions.py`）
  - `test_expected_table_shape()`：`len(ALL_PERMISSIONS) == 14`、`EXPECTED["admin"] == ALL_PERMISSIONS`、`EXPECTED["User"] == frozenset()`、`"product:read" not in EXPECTED["marketing"]`、`"service:reply"` 只在 admin 與 support（防手抄錯）。
  - `test_backend_permissions_match_expected()`：`docker compose exec -T backend node -e "console.log(JSON.stringify(require('./src/utils/permissions').PERMISSIONS))"`（寫法同 `tests/test_trade_checkout.py:271`）→ 每個角色的集合等於 `EXPECTED`；`ROLES` 順序等於 spec §2.1。
  - `test_role_check_rejects_unknown(tx)`：`UPDATE "user" SET role = 'superuser'` → `psycopg.errors.CheckViolation`；`'user'`（小寫）同樣被拒；`pg_constraint` 有 `user_role_check`。
  - `test_role_check_accepts_staff_roles(tx)`：五個值各 INSERT 一列皆成功。
  - `tests/test_migrations.py`：`test_flyway_applied_v1_to_v6` 改名 `test_flyway_applied_v1_to_v7`（集合 ⊇ `{"1",…,"7"}`；契約引用此測試名的地方同步）。
  - `test_change_role_accepts_each_role(api, db, make_user, role)`（parametrize 五個值與 `'user'`）：admin 把新會員改成該角色 → 200、DB 為該值（`'user'` → `'User'`）；`test_change_role_rejects_unknown_role` → 400 `「角色」不是系統提供的選項`。
  - `test_validator_sweep.py`：`SWEEP_JS` 加 `admin.userPurview` target；parametrize 加 `admin.patchUserPurview`（比照 `_search_handler_source` 以函式名切片）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_permissions.py tests/test_migrations.py tests/test_validator_sweep.py -v --tb=short`。預期紅：`permissions.js` 不存在（`test_backend_permissions_match_expected`）、沒有 `user_role_check`（兩支 CHECK 測試）、validator 拒絕新角色（`test_change_role_accepts_each_role` 的新角色）、`test_flyway_applied_v1_to_v7`、sweep 的新 target；`test_expected_table_shape` 只測常數，預期綠。存 `task-1-red.txt`，commit 總覽 `test: 權限預期表、角色 CHECK、五種角色可指派 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docker compose run --rm flyway` 套 V7。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `feat: 角色與權限對照表、V7 角色 CHECK、角色驗證接受五種角色 🟢`；總覽 `docs: 契約記錄 V7 角色約束`。

### Task 2: requirePermission 換掉全部後台守衛、權限矩陣（雙審）

**Files:**
- Create: `backend/src/middlewares/requirePermission.js`、`tests/test_permission_matrix.py`
- Modify: `backend/src/routes/admin.js`（11 處）、`routes/product_admin.js`（6 處）、`routes/promotions.js`（3 處）、`routes/coupons.js`（7 處）（`tests/test_product_routes.py:41-45` 的 `test_admin_detail_still_requires_admin` 不改名、不改動，仍為回歸測試）

**Interfaces:**
- Consumes：Task 1 `permissionsOf`、`hasAnyPermission`；`tests/permission_table.py`。
- Produces（`middlewares/requirePermission.js`）：`requirePermission(...perms: string[]) -> express middleware`：`req.user.role` 沒有其中任一權限 → 403 `您沒有權限進行此操作`；`perms` 為空時啟動即 `throw`（防呆）。路由對照照 spec §3.3（change-info 的 GET 用 `changeinfo:read`，其餘 `changeinfo:write`）。`authorizeRoles.js` 保留給會員端。
- Produces（`tests/test_permission_matrix.py`）：
  - `Endpoint = NamedTuple(id: str, method: str, path: str, perm: str, passed: int | None, json: dict | None = None, params: dict | None = None, p6b: bool = False)`；`path` 可含 `{uuid}`，每次送出換成新的 `uuid4()`（不會命中任何資料）。
  - `ENDPOINTS: list[Endpoint]`：「權限矩陣端點表」的 27 列，`passed` 取 Task 0 Step 5 的實測值（例：`passed=400` 並在行尾註解實測訊息）；Task 11、12、17 各自加列。
  - `role_users` fixture（`scope="module"`，直接以 `db` INSERT 五個角色的會員與 `user_level`，email 用 `p0-` 前綴（會被 `purge_leftover_test_data` 清掉），teardown `delete_user`）；`db_fingerprint`（見「權限矩陣端點表」）。
  - `test_matrix(api, db, role_users, ep, role, record_property)`：`@pytest.mark.parametrize("ep", ENDPOINTS, ids=lambda e: e.id)` × `@pytest.mark.parametrize("role", ROLES)` → 測試 id 為 `test_matrix[<role>-<endpoint>]`；`record_property("status", r.status_code)`。有權限：`r.status_code not in (401, 403)`，且 `ep.passed` 不是 `None` 時 `== ep.passed`（`passed is None` 的列 `p6b=True`，只斷言不是 401／403）；沒有權限：`== 403`、訊息 `您沒有權限進行此操作`、`db_fingerprint` 前後相同。
  - `test_matrix_requires_token(api, ep)` → 401 `請先登入`（沿用 `tests/test_member_auth.py:288-301`）。
  - `test_matrix_covers_every_admin_route()`：Node 端以標記行 `ROUTES<json>` 輸出（同 `SWEEP` 前例，pytest 取以 `ROUTES` 開頭的那一行解析），路徑的 `:param` 一律正規化成 `{uuid}`（例：`/members/:user_id/coupons` → `/members/{uuid}/coupons`），方法轉大寫；`docker compose exec -T backend node -e` **直接 require** `./src/routes/admin`、`./src/routes/product_admin`、`./src/routes/promotions`、`./src/routes/coupons` 四個 router（不 require `server.js`，它在 `:168` 會 `listen`；從 pytest 經 `subprocess` 呼叫容器內 Node 的前例：`tests/test_validator_sweep.py:93-100`、`tests/test_trade_checkout.py:271-274`），讀各自 `.stack` 的 `route.path` 與 `route.methods`，掛載前綴（`''`、`/product`、`/promotions`、`/coupons`）寫在測試裡，組出的 `(method, path)` 集合必須與 `ENDPOINTS` 完全相同（新增路由忘了加矩陣會紅）。
- [ ] **Step 1: 寫紅燈測試**：`tests/test_permission_matrix.py`（依 Interfaces）；另在同檔：
  - `test_upload_guard_runs_before_multer(api, role_users, path)`（parametrize `/product/add`、`/product/images` 於 Task 17 加入）：`marketing` 帶一個 `text/plain` 檔與一個 6MB 的 PNG → **403**（若 multer 先跑會是 400 `只允許上傳圖片格式`／`圖片太大`）；以 `docker compose exec -T backend find /usr/backend/uploads/products -type f` 的列表前後相同。
  - `test_staff_roles_rejected_by_member_apis(api, role_users, role, method, path)`：沿用 `tests/test_member_auth.py:304-311` 的四個端點，加上 `GET /user/orders`、`GET /user/trade/cart/list`，`role` 為三個新工作人員角色 → 403。
  - `test_denied_valid_request_changes_nothing(api, db, role_users, make_user, make_tour, make_order, case, role)`（S1）：只對沒有該權限的角色，送一個「有權限就會成功」的有效請求，目標都是測試自建資料，斷言 403 且目標列不變。`case` 本 Task 先有四個：`members.roles`（`{"user_ids": [新會員], "role": "admin"}` → 該會員仍是 `User`）、`orders.refund`（`make_order` 建已付款訂單 → 仍為 1）、`product.delete`（`make_tour(with_detail=False)` → 行程仍在）、`product.status`（上架行程送 `tour_status: "2"` → 仍為 1）；Task 12 加 `orders.cancel`（`-1` 訂單 → 仍為 -1）。
  - **Review Focus 5** `test_demoted_support_old_token_refund_is_403(api, db, make_user)`：`support` 的 token 先打 `POST /orders/{uuid}/refund` → 404；以 DB 把他改成 `User` → 同一 token 再打 → 403。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_permission_matrix.py tests/test_product_routes.py -v --tb=short`（預期紅：非 admin 的工作人員在有權限的格子回 403；預期綠：`covers_every_admin_route`、`test_matrix_requires_token`、沒有權限的格子、`test_denied_valid_request_changes_nothing`、上傳守衛（現行 `authRole('admin')` 已在 multer 之前）、Review Focus 5 測試的 403 段，都是回歸測試，commit 註明）。存 `task-2-red.txt`，commit 總覽 `test: 權限矩陣（27 支後台端點 × 5 角色）🔴`。
- [ ] **Step 3: 實作**：`requirePermission.js`；四個 route 檔原地替換（順序不動）。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `feat: 後台路由改以權限守衛（requirePermission）🟢`。

### Task 3: 登入三入口回傳 role 與 permissions（單審）

**Files:**
- Modify: `backend/src/controllers/userinfo.js`（`post_user_LoginEmail` `:113-118`、`post_user_LoginGoogle` 約 `:241-246`、`get_user_loginStatus` `:371-376` 的 `user` 物件）
- Test: `tests/test_permissions.py`

**Interfaces:**
- Consumes：Task 1 `permissionsOf`。
- Produces：三個回應的 `data.user` 多 `role: string`、`permissions: string[]`（`permissionsOf(user.role)`）；`login/status` 以 DB 的 `role` 為準。

- [ ] **Step 1: 寫紅燈測試**：`test_login_email_returns_role_and_permissions(api, make_user, role)`（五個角色；`set(permissions) == EXPECTED[role]`、無重複、`role` 相符）；`test_login_status_returns_role_and_permissions(api, make_user, role)`；`test_login_status_reflects_role_change(api, db, make_user)`（DB 改成 `support` 後 status 立即回 support 的權限）；`test_login_google_returns_role_and_permissions(api, google)`（沿用 `tests/test_google_login.py` 的 `google` fixture，新會員 → `User`、`[]`）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_permissions.py tests/test_google_login.py -v --tb=short`。預期紅：三個入口的 `data.user` 沒有 `role`／`permissions`（KeyError 或斷言失敗）。存 `task-3-red.txt`，commit 總覽 `test: 登入與登入狀態回傳角色與權限 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `feat: 登入與登入狀態回傳 role、permissions 🟢`。

### Task 4: 後台版面、路由守衛、Header（雙審）

**Files:**
- Create: `frontend/src/layouts/AdminLayout.vue`、`frontend/src/views/admin/manage/AdminPlaceholderPage.vue`、`e2e/test_admin_access.py`
- Modify: `frontend/src/router/index.js:133-166`（`manage` 改掛 `AdminLayout`、加 `meta`、全域 `beforeEach` `:191-207`）、`stores/userStore.js`、`utils/api.js:218`、`:657`、`components/HeaderComponent.vue:44-73,119-128`、`views/admin/loginPage.vue`、`views/admin/manage/dashboardPage.vue`

**Interfaces:**
- Consumes：Task 3 的 `login/status` 回應。
- Produces（`userStore`）：`role: string | null`、`permissions: string[]`（不寫入 localStorage）、`statusLoaded: boolean`；`setStatus(user)`、`can(perm: string) -> boolean`、`isStaff` getter（`permissions.length > 0`）；`logout()` 清空這三者。
- Produces（`api.js`）：`get_user_status()` 回傳的 `user` 含 `role`、`permissions`；修 `:218` 未使用變數與 `:657` 無用 try/catch（spec §8 第 7 點）。
- Produces（router）：`beforeEach` 在 `!userStore.statusLoaded && localStorage.authToken` 時先呼叫一次 `get_user_status()`，**只寫入 `role`、`permissions`、`statusLoaded`**：失敗（401、網路錯誤）時不登出、不導向，`permissions` 維持 `[]`（`login/status` 在 `isAuthExempt` 內，interceptor 也不會登出）；登入成功後 `post_user_LoginEmail`／Google 回呼再呼叫一次。導向只發生在目標路由（含父層）有 `meta.permission`／`meta.staff`／`meta.roles` 時，其餘路由的既有行為不變，`e2e/test_member_flow.py:330-366`（過期 token 開 resetpw、register、forgotpw）的回歸測試必須維持綠。`dashboard` 路由帶 `meta.staff: true`。目標路由（含父層）有 `meta.permission` 或 `meta.staff` 或 `meta.roles` 時：未登入 → `/admin/login`；沒有該權限 → `isStaff` 導 `{ name: 'dashboard' }`，否則導 `/`。`authPages` 已登入的導向：`isStaff` → `dashboard`，否則照舊 `/admin/userprofile`。**本 Task 一次註冊共用約定的全部後台路由**（含 `meta`），還沒做的頁面先指向佔位元件 `views/admin/manage/AdminPlaceholderPage.vue`（顯示 `建置中`），Task 9、13、18 只把 `component` 換成真正的頁面，避免選單的具名 `router-link` 指到未註冊的路由。
- Produces（`AdminLayout.vue`）：左側選單只列有權限的項目（`admin-menu-*`）；上方顯示 `userStore.userName` 與角色中文（`admin` 超級管理員、`product_manager` 商品管理員、`marketing` 行銷、`support` 客服，`data-testid="admin-current-role"`）與登出；內容 `<router-view>`。`dashboardPage.vue` 顯示角色與可用功能的入口卡片，不做圖表。
- Produces（Header）：`userStore.isStaff` 時顯示 `後台`（`header-admin-link` → `/admin/manage/dashboard`），隱藏會員中心五個連結與購物車（桌機與手機）。

- [ ] **Step 1: 寫紅燈測試**（`e2e/test_admin_access.py`）：`test_member_typing_admin_url_goes_home(page, make_user)`（`#/admin/manage/dashboard` → URL 為 `#/`）；`test_guest_admin_url_goes_login(page)`；`test_staff_sees_admin_link_not_member_links(page, make_user)`（`product_manager`：`header-admin-link` 可見、`購物車` 與 `會員資訊` 連結 0 個）；`test_dashboard_shows_role_and_menu(page, make_user, role, expected_menu)`（parametrize 四個工作人員角色 → `admin-current-role` 文字、選單集合：admin 全部四項；`product_manager` dashboard＋products；`marketing` dashboard＋members；`support` dashboard＋products＋orders＋members）；`test_only_admin_can_open_website_and_service(page, make_user, role)`；`test_staff_login_lands_on_dashboard(page, make_user)`（UI 以 `TEST_PASSWORD` 登入 → `**/#/admin/manage/dashboard`）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_admin_access.py -v --tb=short`。預期紅：沒有守衛（會員與訪客能開後台 URL）、沒有 `header-admin-link`、`admin-current-role`、選單與 `meta.roles`，工作人員登入後導向會員中心。存 `task-4-red.txt`，commit 總覽 `test: 後台守衛、選單、Header 工作人員入口 E2E 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docker compose exec -T frontend npx --no-install eslint src/utils/api.js src/router/index.js src/stores/userStore.js src/layouts/AdminLayout.vue src/components/HeaderComponent.vue` 0 error。
- [ ] **Step 4: 綠燈**：`uv run pytest e2e -q`。commit frontend `feat: 後台獨立版面、依權限的選單與路由守衛、Header 工作人員入口 🟢`。

## 第二批：會員與角色

### Task 5: 會員列表與詳情（雙審）

**Files:**
- Create: `backend/src/utils/sqlText.js`、`tests/test_admin_members.py`
- Modify: `backend/src/controllers/admin.js:7-27`（`get_userinfo`）、`utils/Validator/admin_Validator.js:47-52`（`userinfoSchema`）、`middlewares/admin/index.js:8-25`（`getUserinfo` 改 `userMessage`）、`tests/test_permission_matrix.py`（`members.list` 漂移）、`tests/test_validator_sweep.py`

**Interfaces:**
- Produces：`escapeLike`（共用約定）。
- Produces（API）：`GET /admin/members`：query `keyword`（trim，最長 100，可空）、`role`（`ROLES` 之一）、`page`／`limit`／`lang` 以 `pagingSchema` 取預設（選填）；SQL 依「列表 SQL 形狀」，`filtered` 為 `SELECT user_id, name, email, role, created_at FROM "user" WHERE (keyword 為空 OR name ILIKE OR email ILIKE) AND (role 為空 OR role = $r)`，排序 `created_at DESC, user_id`；`dbdata = { data, total }`。`GET /members/:user_id` 不改（`user_adminList` 已有 `角色`）。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_admin_members.py`；建立的會員 email 用 `p0-` 前綴）：`test_members_list_has_role_and_total`（建 3 個名字含本測試專屬關鍵字（`uuid4().hex[:8]`）的會員，`keyword=<該關鍵字>` → 每筆含 `role`、`total == 3`；不比對全表筆數）；`test_members_list_params_optional`（不帶參數 → 200）；`test_members_keyword_matches_name_or_email`；`test_members_role_filter`（`role=support` → 全部是 support）；`test_members_sort_tie_break`（三個帶專屬關鍵字的會員以 DB 設相同 `created_at`，`keyword` 隔離、`limit=2` → 依 `user_id` 遞增、連續兩頁不重複不遺漏）；**Review Focus 2** `test_members_page_past_end_keeps_total`（`page` 超過最後一頁 → `data == []`、`total` 為實際值）；**Review Focus 3** `test_members_keyword_percent_is_literal`（建一個名字含 `%` 的會員與一個不含的 → `keyword=%` 只回前者）；`test_members_bad_role_is_400`（`「角色」不是系統提供的選項`）。`test_permission_matrix.py`：`members.list` 的探測改成不帶參數、`passed=200`。sweep 加 `admin.userinfo` target 與 `admin.getUserinfo`。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_members.py tests/test_permission_matrix.py tests/test_validator_sweep.py -v --tb=short`。預期紅：列表沒有 `role`／`total`、不帶參數回 400、`keyword`／`role` 被忽略、超出頁數時沒有 `total`、矩陣 `members.list` 新探測回 400。存 `task-5-red.txt`，commit 總覽 `test: 後台會員列表（角色、總數、搜尋、篩選、穩定排序）🔴`。
- [ ] **Step 3: 實作**：依 Interfaces。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`（含 `test_api_smoke.py`）。commit backend `feat: 後台會員列表回傳角色與總數，支援關鍵字與角色篩選 🟢`。

### Task 6: 換角色：不能改自己、鎖內確認操作者仍是 admin、併發（雙審）

**Files:**
- Create: `backend/src/utils/roles.js`
- Modify: `backend/src/controllers/admin.js:55-82`（`patch_userPurview`）、`tests/conftest.py`（新增 `wait_until_blocked_by`）、`tests/test_admin_members.py`、`docs/lock-order.md`（新增 §12 換角色）

**Interfaces:**
- Produces（`utils/roles.js`）：`changeRoles(client, operatorId: string, userIds: string[], role: string) -> Promise<Array<{ user_id, name, email, role }>>`；呼叫端 `BEGIN`／`COMMIT`（同 `trade.js` 慣例），錯誤丟 `TradeError`（`utils/trade.js`）。流程（spec §4.2，依 spec §13 第 1 點修訂）：`role` 為 `'user'` 先正規化成 `'User'`；`userIds` 含 `operatorId` → 400 `不能修改自己的角色`；`SELECT user_id FROM "user" WHERE role = 'admin' ORDER BY user_id FOR UPDATE`；**操作者不在這批被鎖住的 admin 列中 → 403 `您沒有權限進行此操作`**；`UPDATE "user" SET role = $1, updated_at = now() WHERE user_id = ANY($2) RETURNING user_id, name, email, role`。**沒有 409 計數分支**：操作者在鎖內仍是 admin、且不能改自己，所以結束時至少保留操作者本人，admin 歸零在結構上不可能。
- Produces（`tests/conftest.py`）：`wait_until_blocked_by(db, holder_pid: int, timeout: float = 10.0) -> None`（輪詢 `pg_stat_activity WHERE wait_event_type = 'Lock' AND %s = ANY(pg_blocking_pids(pid))` 直到至少一筆，逾時 `pytest.fail`；寫法同 `tests/test_trade_payment.py:565-578`，該檔私有版本不動）。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_admin_members.py`；所有 admin 都是 `make_user(role="admin")`，**seed 的 bob 不動**，GC9 不開例外）
  - `test_change_own_role_is_400`（admin 的 `user_ids` 含自己與另一人 → 400、兩人都不變）。
  - `test_demoted_operator_blocked_inside_lock_is_403(api, db, make_user)`（三人情境，測鎖內檢查本身）：建 admin A、B 與會員 C（`role="support"`）。要讓 B 的請求**通過 `requirePermission` 之後、取得鎖之前**被降級：holder 連線先 `SELECT user_id FROM "user" WHERE role = 'admin' ORDER BY user_id FOR UPDATE`（鎖住所有 admin 列，含 B）→ 背景以 B 的 token 送「把 C 改成 `User`」（`requirePermission` 讀已提交的 role，B 仍是 admin，放行；`changeRoles` 的 `FOR UPDATE` 卡在 holder）→ `wait_until_blocked_by(db, holder_pid)` → holder 在同一交易內 `UPDATE "user" SET role = 'User' WHERE user_id = B`（扮演「A 先降級 B」）後 `COMMIT` → B 的請求重新評估 `WHERE role = 'admin'`，B 不在結果中 → **403** `您沒有權限進行此操作`；DB：C 仍是 `support`、B 是 `User`、A 仍是 admin。
  - `test_demoted_operator_sequential_is_403`（回歸測試，循序版）：A 先降級 B（200）→ B 再送降級 C → 403（由 `requirePermission` 每次查 DB 擋下）、C 不變。
  - `test_mutual_demotion_one_200_one_403(api, db, make_user)`（spec §9.2 併發，依 spec §13 第 1 點改寫）：兩個 `make_user(role="admin")` A、B，`threading.Barrier(2)` 同時送「A 降 B」「B 降 A」，8 輪（每輪以 DB 把兩人重設為 admin）→ 每輪狀態碼排序後 `== [200, 403]`、兩人中恰好一位仍是 admin、沒有 500（寫法同 `tests/test_trade_refund.py:190-213`）。
  - `test_batch_update_is_atomic`（`user_ids` 含一個不存在的 UUID → 404 `user_id 不存在`（沿用 middleware）、其他人都不變）；`test_role_change_takes_effect_immediately`（降級後同一 token 打後台 → 403；回歸測試）。
  - 不寫「只剩一位 admin → 409」（spec §9.2 該條已依 spec §13 第 1 點刪除），也不用 `node -e` 模擬。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_members.py tests/test_member_auth.py -v --tb=short`；兩支併發測試各跑 10 次：`for t in test_demoted_operator_blocked_inside_lock_is_403 test_mutual_demotion_one_200_one_403; do for i in $(seq 10); do uv run pytest tests/test_admin_members.py::$t -q --tb=line; done; done`。預期紅：改自己目前 200；鎖內測試的 B 請求不開交易、直接 200 並改到 C；互相降級兩個都 200；`test_role_change_takes_effect_immediately`、循序 403 為回歸測試。存 `task-6-red.txt`，commit 總覽 `test: 換角色不能改自己、鎖內確認操作者仍是超級管理員（含併發）🔴`。
- [ ] **Step 3: 實作**：`changeRoles`；`patch_userPurview` 改成 `pool.connect` → `BEGIN` → `changeRoles(client, req.user.id, …)` → `COMMIT`，`TradeError` 時 `ROLLBACK` 並回其狀態碼。`docs/lock-order.md` 新增 §12：只鎖 `user`（規範第 1 位）的 admin 列 `FOR UPDATE ORDER BY user_id`，之後只 UPDATE 同表；兩個換角色請求以相同順序鎖同一批列，不成環；Google 登入 `FOR UPDATE`（§10）與 checkout 的 `FOR NO KEY UPDATE` 只會排隊；列出 `file:line` 與測試名。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `fix: 換角色改為單一交易，不能改自己、鎖內確認操作者仍是超級管理員 🟢`；總覽 `docs: 上鎖順序新增換角色`。

### Task 7: 解除優惠券綁定只限未使用、未保留（雙審）

**Files:**
- Modify: `backend/src/controllers/admin.js:268-296`（`delete_user_couponAssign`）、`tests/test_admin_members.py`、`docs/lock-order.md`（「共同前提」第 2 條、§10 `admin.js:274` 條目、新增 §13）

**Interfaces:**
- Produces：`DELETE /admin/members/:user_id/coupons/unbind`：`BEGIN` → `SELECT user_coupon_id, status, order_id FROM user_coupon WHERE user_id = $1 AND coupon_id = $2 FOR UPDATE`（`(user_id, coupon_id)` 有唯一約束，V1 `:420`，至多一列；查無 → `ROLLBACK`、404 `查無此優惠卷綁定`，沿用 middleware 訊息，防併發刪除）→ 不是（`status = 0` 且 `order_id IS NULL`）→ `ROLLBACK`、409 `只能解除未使用的優惠券` → 否則 `DELETE … WHERE user_coupon_id = $1`、`COMMIT`、200 `解除綁定成功`。

- [ ] **Step 1: 寫紅燈測試**：`test_unbind_unused_coupon_ok`（`make_coupon(user)` → 200、列消失）；`test_unbind_reserved_coupon_is_409`（`make_coupon(user, status=-1)` 並以 DB 綁 `order_id` → 409、列仍在）；`test_unbind_used_coupon_is_409`（`status=1`）；`test_unbind_waits_for_reservation_then_409`（決定性：holder 以 UPDATE 把該列改成 `status = -1`、`order_id` 不提交 → 背景送 unbind → `wait_until_blocked_by` → holder commit → 409、列仍在）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_members.py -k unbind -v --tb=short`。預期紅：保留中與已使用的券目前都被刪掉、回 200；holder 測試不會等鎖、直接刪除。存 `task-7-red.txt`，commit 總覽 `test: 解除綁定不可刪掉已使用或保留中的券 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docs/lock-order.md` 新增 §13（只鎖 `user_coupon` 一列，取得後只刪該列；`reserveDiscount` 是 `orders → user_coupon`，不會反向等待），「共同前提」第 2 條與 §10 對應條目改寫為現況並標 P6a。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `fix: 解除優惠券綁定只限未使用且未保留，鎖定後再刪 🟢`；總覽 `docs: 上鎖順序新增解除綁定、移除已知限制`。

### Task 8: seed 來源一次改完：工作人員帳號＋無折扣 NULL（雙審：共用 seed；⛔ 本階段唯一一次開發中的 `down -v`）

**Files:**
- Modify: `db/seed-build/extra_seed.sql`（新增 `INSERT INTO "user"` 與 `INSERT INTO "user_level"`，欄位清單與來源檔完全相同；訂單的 13 處 `'none'` → `NULL`）、`db/seed-build/build_seed.py`（必要時更新 `DATE_COUNT`、`IMAGE_COUNT` 等斷言常數）、Regenerate `db/seed/R__seed.sql`
- Modify: `tests/test_seed.py:17-25,55,79-83` 與 `ORDERS`（`"none"` → `None`，GC17）、`tests/test_build_seed.py`、`tests/db_contract.py`、`docs/db-contract.md`（§0.1 seed 目標值、seed 訂單表的 `discount_type`）

**Interfaces:**
- Produces：共用約定「seed 工作人員」三列。`extra_seed.sql` 的寫法（S5）：`password` 直接寫 `build_seed.py` 的 `SEED_PASSWORD_HASH` 字面值（不用 `FAKE_HASHES`，避開 `fix_password_hashes` 的「每個假雜湊恰好一次」斷言）；`user_id` 與 `level_id` 用佔位字面值（`'extra-user-pm'`、`'extra-level-pm'` 等，比照 `extra-order-02` 的慣例），由 `remap_ids` 依自然鍵（`user` 為 email）重映射成 v4，`user_level.user_id` 跟著換。`tests/test_seed.py` 新常數 `SEED_STAFF = {"pm@example.com": "product_manager", "marketing@example.com": "marketing", "support@example.com": "support"}`；`SEED_USERS`（三位會員）不變，所以依它的購物車、訂單斷言不受影響；`SEED_COUNTS` 的 `user` 與 `user_level` 改 6；seed 的 `orders.discount_type` 只有 `NULL`、`'coupon'`、`'point'`。
- 為什麼併在這裡：spec §8 第 2 點的 seed 部分（發現 P2）和工作人員帳號都要改 seed 來源，而 `R__seed` 是 `ON CONFLICT DO NOTHING`，改了既有列就必須 `down -v`；一次改完，第三批的 Task 10 只剩 V8 與程式寫入點，不必再 `down -v`。

- [ ] **Step 1: 寫紅燈測試**：`test_seed_roles_match_authorize_roles` 改為斷言 `SEED_USERS | SEED_STAFF`；`test_seed_staff_have_level_row`（三人各 1 列 `user_level`，`travel_point = 0`）；`test_seed_staff_can_get_login_status`（以 `login_token` 簽 token 打 `login/status`）→ `permissions` 等於 `EXPECTED`；（主鍵 v4 不另寫：既有的 `tests/test_seed.py:162` `test_seed_primary_keys_are_v4` 已掃 `SEED_COUNTS` 的每一張表）；`test_seed_orders_have_no_none_discount_type`（seed 訂單 `discount_type = 'none'` 為 0 筆）；`SEED_COUNTS` 與 `ORDERS` 改值；`tests/test_build_seed.py` 對 `build()` 產物斷言三人存在且角色正確、產物不含 `'none'` 的訂單折扣。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_seed.py tests/test_build_seed.py tests/test_db_contract.py -v --tb=short`。預期紅：筆數 `user`／`user_level` 仍是 3、三個工作人員不存在、seed 訂單仍有 `'none'`、`build()` 產物不含工作人員。存 `task-8-red.txt`，commit 總覽 `test: seed 新增商品管理員、行銷、客服帳號，無折扣改為 NULL 🔴`。
- [ ] **Step 3: 實作**：改 `extra_seed.sql`；`uv run python db/seed-build/build_seed.py` 重產（不得手改 `R__seed.sql`）；新列不含日期與 `example.com` 圖片字面值時，`DATE_COUNT`／`IMAGE_COUNT` 不變，若有就照 assert 實際值更新並在 commit 註明。
- [ ] **Step 4: 重建 DB**：⛔ 停下，提醒使用者自己執行 `! docker compose down -v`；完成後 `docker compose up -d --build`。
- [ ] **Step 5: 綠燈**：`uv run pytest tests -q`。commit 總覽 `feat: seed 新增三個工作人員帳號、無折扣改為 NULL 🟢`（`extra_seed.sql`、`build_seed.py`、`R__seed.sql`）；總覽 `docs: 契約 seed 目標值加入工作人員與無折扣 NULL`。

### Task 9: 後台會員頁（雙審）

**Files:**
- Create: `frontend/src/views/admin/manage/membersPage.vue`、`memberDetailPage.vue`、`e2e/test_admin_members.py`
- Modify: `frontend/src/router/index.js`（`adminMembers`、`adminMemberDetail` 的 `component` 換成新頁面）、`utils/api.js:24-50`（`isMemberApi`）與新增函式

**Interfaces:**
- Consumes：Task 5、6 的 API；Task 4 的 `userStore.can`。
- Produces（`api.js`，spec §7.2）：新常數 `apiUrl_admin = ${baseUrl}/api/${version}/admin`，`isMemberApi` 以 `startsWith(apiUrl_admin)` 納入（與第一支會打後台 API 的頁面同一個 Task，才有紅燈）；`get_admin_members({ keyword, role, page = 1, limit = 20 })`、`get_admin_member(userId)`、`patch_member_roles(userIds: string[], role: string)`；錯誤沿用 `tradeRequest`。
- Produces（頁面）：列表每筆 `admin-member-row`（姓名、email、角色中文），搜尋框、角色下拉、`上一頁`／`下一頁`；詳情顯示會員資料，`can('role:write')` 時才顯示角色下拉與按鈕 `儲存角色`，成功 Swal `角色已更新`；操作者本人不顯示下拉。

- [ ] **Step 1: 寫紅燈測試**（`e2e/test_admin_members.py`）：`test_admin_lists_and_filters_members(page, make_user)`；`test_marketing_can_view_but_not_change_role(page, make_user)`（無 `儲存角色`）；**Review Focus 5** `test_demoted_staff_reload_loses_menu(page, browser, make_user)`（admin 在詳情把 `support` 改成 `product_manager` → 以另一個 context 開著 support 的後台頁 `reload()` → 選單沒有 `admin-menu-orders`、有 `admin-menu-products`；spec §9.5）；`test_admin_cannot_change_own_role_in_ui(page, make_user)`；`test_admin_api_401_redirects_to_login(page, db, make_user)`（頁面載入時 token **有效**：admin 開 `#/admin/manage/members`、列表載入完成；之後以 DB 改該會員的 `password`（換成另一個 bcrypt，`pwv` 因此不符，`utils/authToken.js` 驗證回 401）→ 在頁面上搜尋或按 `下一頁` 觸發 `GET /admin/members` → 斷言 URL 為 `**/#/admin/login`、`page.evaluate("localStorage.getItem('authToken')") is None`；`isMemberApi` 沒納入 `/admin` 時只會跳「登入已過期」而不導頁，此測試必紅）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_admin_members.py -v --tb=short`。預期紅：會員頁仍是佔位元件；401 測試因 `isMemberApi` 沒有 `/admin` 而停在原頁。存 `task-9-red.txt`，commit 總覽 `test: 後台會員列表、詳情、換角色 E2E 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint 0 error。
- [ ] **Step 4: 綠燈**：`uv run pytest e2e -q`。commit frontend `feat: 後台會員列表與詳情、換角色 🟢`。

## 第三批：訂單

### Task 10: 「無折扣」在程式寫入點統一成 NULL、V8（雙審；不需 `down -v`，seed 已在 Task 8 改好）

**Files:**
- Create: `backend/migrations/V8__p6a_no_discount_null.sql`
- Modify（寫入點）：`backend/src/controllers/discounts.js:128`（取消折扣寫 `'none'` → `NULL`）、`utils/trade.js:343-345`（`reserveDiscount` 結尾以 `:298` 的 `type` 寫入，`'none'` 時改寫 `NULL`）
- 讀取點逐一確認（行為寫進 ledger，改動只限下列）：`utils/trade.js:64`（已退款分支 `discount_type ?? 'none'`，NULL 照樣輸出 `'none'`，不改）；`:83`（`computePayable` 的預設值，不讀 DB，不改）；`:298`（`reserveDiscount` 的請求型別，不讀 DB，不改）；`controllers/checkout.js:176`（請求的 `discount.type` 預設，不讀 DB，不改）；`:216`（比對的是 `computePayable` 的輸出，仍是 `'none'`，不改）；**`:281`（`get_user_CheckoutOrder` 回應 `discount.type` 直接輸出 DB 值）**：改完後原本回 `'none'` 的情境改回 `null`；前端 `views/front/pay.vue:197-208` 只比對 `'coupon'`／`'point'`，`null` 與 `'none'` 走同一分支，`tests/test_trade_checkout.py:844` 已斷言 `null`，所以不加轉換（發現 P2，見 spec §13 第 2 點）。`R__views_functions.sql` 與 `tests/db_contract.py` 沒有任何 `discount_type` 與 `'none'` 的比對（`grep -n "none\|discount_type" backend/migrations/R__views_functions.sql` 無結果）。
- Modify（測試）：`tests/test_trade_checkout.py:432,591,818`（`_order_discount`（`:310`）回傳的 `("none", None)` → `(None, None)`，GC17）、`tests/test_migrations.py`（`_v1_to_v8`）、`docs/db-contract.md`（`orders.discount_type` 的值）

**Interfaces:**
- Produces（V8）：`UPDATE orders SET discount_type = NULL WHERE discount_type = 'none'`；結尾 `DO $$` 斷言已無 `'none'`（處理既有 volume 與執行期產生的列；seed 已在 Task 8 改好）。
- Produces：DB 的 `orders.discount_type` 只有 `NULL`、`'coupon'`、`'point'`；`computePayable` 輸出的 `discount_type: 'none'` 不變（spec §13 第 2 點）。

- [ ] **Step 1: 寫紅燈測試**：`test_cancel_discount_writes_null`（取消折扣後 DB `discount_type IS NULL`）；`test_preview_without_discount_writes_null`（preview `type: none` → NULL）；`test_no_none_discount_type_in_db(db)`（`count(*) WHERE discount_type = 'none'` 為 0）；`test_payable_still_reports_none_for_null`（preview 無折扣後 `GET /user/orders/:id` 的 `money.discount_type == 'none'`）；`test_checkout_order_discount_type_null_without_discount`（preview 無折扣後 `get_user_CheckoutOrder` 回 `discount.type is None`）；`test_flyway_applied_v1_to_v8`；改三處既有斷言。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_trade_checkout.py tests/test_member_orders.py tests/test_migrations.py -v --tb=short`。預期紅：取消折扣與無折扣 preview 仍寫 `'none'`、`test_no_none_discount_type_in_db`（執行期產生的列）、`test_flyway_applied_v1_to_v8`、改過的三處既有斷言；`test_payable_still_reports_none_for_null`、`test_checkout_order_discount_type_null_without_discount` 為回歸測試。存 `task-10-red.txt`，commit 總覽 `test: 無折扣在 DB 一律為 NULL，API 回應維持 none 🔴`。
- [ ] **Step 3: 實作**：V8 與兩個寫入點；`docker compose run --rm flyway`。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `fix: 無折扣一律寫入 NULL；V8 轉換既有資料 🟢`；總覽 `docs: 契約更新 orders.discount_type 的值`。

### Task 11: 後台訂單列表與詳情；會員訂單列表同一寫法（雙審）

**Files:**
- Create: `backend/src/utils/orderRead.js`、`utils/Validator/adminOrders_Validator.js`、`tests/test_admin_orders.py`
- Modify: `backend/src/controllers/orders.js:15-36`（`orderColumns`、`baseFields` 搬到 `orderRead.js`）、`:40-81`（`get_orders` 改列表 SQL 形狀）、`:115`（`payments` 排序加 `p.payment_id`）、`controllers/admin.js`、`middlewares/admin/index.js`、`routes/admin.js`、`tests/test_permission_matrix.py`、`tests/test_validator_sweep.py`、`tests/test_member_orders.py`

**Interfaces:**
- Produces（`utils/orderRead.js`）：`orderColumns(alias: string) -> string`、`baseFields(row) -> object`（原樣搬移，參數 `$1` 期限分鐘、`$2` 交易時限秒）。
- Produces（validator）：`adminOrderListSchema`：`payment_status`（逗號分隔，每個值 ∈ {-1,0,1,2,3,4}，訊息 `「訂單狀態」不是系統提供的選項`）、`keyword`（trim、最長 100）、`date_from`／`date_to`（`strictDate('建立日期起')`／`strictDate('建立日期迄')`，`date_from > date_to` → 400 `「建立日期起」不可晚於「建立日期迄」`）＋ `pagingSchema`。
- Produces（API，`requirePermission('order:read')`）：
  - `GET /admin/orders`：`filtered` = `orders o JOIN "user" u` 加篩選：`o.payment_status = ANY($s)`；`keyword` → `(o.order_id::text ILIKE $k || '%' ESCAPE '\' OR u.email ILIKE '%' || $k || '%' ESCAPE '\')`（`$k = escapeLike(keyword)`）；日期 → `(o.created_at AT TIME ZONE 'Asia/Taipei')::date BETWEEN …`；排序 `o.created_at DESC, o.order_id`。每筆 `{ order_id, created_at, payment_status, status_label, payment_in_progress, is_overdue, deadline, payable, member: { name, email }, first_item_title }`（`payable` 取 `computePayable`；`first_item_title` 可能為 null）；`dbdata = { data, total }`。不開交易、不呼叫 `expireIfOverdue`。
  - `GET /admin/orders/:order_id`（`orderIDSchema`）：查無 404 `查無此訂單項目`；回 `{ ...baseFields, shipping: { address, phone, payment_type }, money: computePayable 的 5 欄, items（同會員明細）, payments: [{ payment_id, created_at, result_time, result, payment_method }]（`created_at DESC, payment_id`）, discount: { coupon: { code, discount, status } | null, used_point: number }（`used_point = SUM(-point) FILTER (WHERE type IN ('減少_確認中', '減少'))`，該訂單的 `point_record`；退款的 `退款退回`／`退款收回` 不計入，只出現在 `point_records`）, point_records: [{ point_id, created_at, type, point }]（`created_at, point_id`）, member: { user_id, name, email } }`。
  - 會員 `GET /user/orders`（spec §8 第 4 點）：改用列表 SQL 形狀，`total` 與資料同一語句；排序已有 tie-break（`:57`，發現 P6）。
  - `ENDPOINTS` 加 `orders.list`（GET `/orders`，探測不帶參數）、`orders.detail`（GET `/orders/{uuid}`），`passed` 實測後填入。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_admin_orders.py`）：`test_admin_orders_list_fields(api, db, make_user, make_tour, make_order)`；`test_admin_orders_filter_status_multi`（`payment_status=0,1`）；`test_admin_orders_keyword_order_prefix_or_email`；**Review Focus 3** `test_admin_orders_keyword_underscore_is_literal`；**Review Focus 4** `test_admin_orders_date_filter_uses_taipei_day`（同一個新會員的兩張訂單，以 DB 設 `created_at = '2026-01-10 15:30+00'` 與 `'2026-01-10 16:30+00'`，加 `keyword=<該會員 email>` 隔離，`date_from=date_to=2026-01-10` → 只回前者）；`test_admin_orders_total_matches_and_stable_order`（同一個新會員的 3 張訂單、以 DB 設相同 `created_at`，`keyword=<該會員 email>` 隔離 → `total == 3`、依 `order_id`、兩頁不重複不遺漏）；**Review Focus 2** `test_admin_orders_page_past_end_keeps_total`；`test_admin_orders_overdue_flag_not_written`（`-1` 訂單 61 分鐘前 → `is_overdue is True`、DB 仍 -1）；`test_admin_order_detail_full(api, db, make_user, make_tour)`（`ready_order` 用點數 50 → `discount.used_point == 50`、`point_records` 含 `減少_確認中`、`member.email` 相符）；`test_admin_order_detail_paid_used_point`（同上再 `start_payment`＋`success_notify` 付清 → `used_point == 50`、`point_records` 含 `減少`；再退款 → `used_point` 仍 50，`point_records` 多 `退款退回 50`）；`test_admin_order_detail_404`；`test_admin_order_detail_first_item_null_ok`（以 DB 刪 order_item 後列表 `first_item_title is None`、不 500）；`test_admin_orders_bad_status_is_400`；`test_admin_orders_date_range_reversed_is_400`。`tests/test_member_orders.py` 加 `test_orders_page_past_end_keeps_total`、`test_order_detail_payments_tie_break`。矩陣加兩列；sweep 加 `adminOrders.list` target 與 `admin.getAdminOrders`。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_orders.py tests/test_member_orders.py tests/test_permission_matrix.py tests/test_validator_sweep.py -v --tb=short`。預期紅：`/admin/orders*` 路由不存在（404）、矩陣兩列與涵蓋測試；`test_orders_page_past_end_keeps_total` 在現行兩次查詢下可能已綠（回歸測試，commit 註明），`test_order_detail_payments_tie_break` 以 DB 設兩筆相同 `created_at` 的付款紀錄，連跑 10 次至少一次順序不符。存 `task-11-red.txt`，commit 總覽 `test: 後台訂單列表與詳情、列表總數與資料同一快照 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces（不新增索引，發現 P8）。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `feat: 後台訂單列表與詳情；會員訂單列表總數改為同一查詢 🟢`。

### Task 12: 手動取消訂單（雙審）

**Files:**
- Create: `tests/test_order_cancel.py`
- Modify: `backend/src/utils/trade.js`（新增 `cancelOrder`，匯出）、`routes/orders.js`、`controllers/orders.js`、`middlewares/orders/index.js`、`routes/admin.js`、`controllers/admin.js`、`middlewares/admin/index.js`、`tests/test_permission_matrix.py`、`tests/test_validator_sweep.py`、`docs/lock-order.md`（新增 §14 取消訂單、「例外 A 實際出現的位置」加一條）

**Interfaces:**
- Produces（`utils/trade.js`）：`cancelOrder(client, orderId: string, userId: string | null) -> Promise<{ expired: boolean }>`：呼叫端已 `BEGIN`。`lockOrder(client, orderId, userId)` 為 null → `TradeError(404, '查無此訂單項目')`；狀態不是 -1／0 → `TradeError(409, '只有待付款的訂單可以取消')`；`expireIfOverdue` 為真 → 回 `{ expired: true }`（**呼叫端必須 COMMIT** 後回 409 `訂單已逾時`）；`paymentInProgress` → `TradeError(409, '付款處理中，請稍後再試')`；否則 `setOrderStatus(2)` → `releaseReservations` → `clearOrderDiscount` → 回 `{ expired: false }`。
- Produces（API）：會員 `POST /api/v1/user/orders/:order_id/cancel`（`auth, authRole('User'), mw.postCancel, controller.post_cancelOrder`，`userId = req.user.id`）；後台 `POST /api/v1/admin/orders/:order_id/cancel`（`auth, requirePermission('order:cancel'), mw.postCancelOrder, controller.post_cancelOrder`，`userId = null`）；兩者都用 `orderIDSchema`，成功 200 `訂單已取消`、`dbdata = { order_id, payment_status: 2 }`。矩陣加 `orders.cancel` 列，`test_denied_valid_request_changes_nothing` 加 `orders.cancel` case。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_order_cancel.py`）
  - 狀態：`test_member_cancel_status_minus1_and_0(api, db, make_user, make_tour, status)`（以 `checkout` 建 -1、`ready_order` 建 0 → 200、`order_status == (2, {2})`）；`test_cancel_non_pending_is_409(status)`（`make_order` 建 1、2、3、4 → 409 `只有待付款的訂單可以取消`、狀態不變）；`test_member_cancel_others_order_is_404`；`test_support_cancels_any_users_order`（`make_user(role="support")` → 200）；`test_cancel_overdue_turns_expired`（`created_at` 61 分鐘前 → 409 `訂單已逾時`、`order_status == (4, {4})`）；`test_cancel_in_progress_is_409`（`start_payment` 後 → 409 `付款處理中，請稍後再試`、狀態仍 0）。
  - 取消後的釋放（spec §8 第 5 點）：`test_cancel_releases_reserved_points`（`ready_order` 用點數 50 → 取消後 `減少_確認中` 0 筆、`travel_point` 不變、`discount_type IS NULL`、`discount_price IS NULL`）；`test_cancel_releases_reserved_coupon`（`make_coupon(user)` 保留 → 取消後 `status == 0`、`order_id IS NULL`）。
  - 併發：`test_cancel_waits_for_other_cancel_then_409`（holder 扮演先到的取消：`SELECT … FROM orders WHERE order_id = $1 FOR UPDATE` 後把 `orders`／`order_item` 改成 2 不提交 → 背景送取消 → `wait_until_blocked_by` → holder commit → 409 `只有待付款的訂單可以取消`）；`test_concurrent_cancel_once`（`Barrier(2)` 兩個取消同時送 → `sorted == [200, 409]`，寫法同 `test_trade_refund.py:190-213`）；`test_cancel_and_summary_no_deadlock`（`Barrier(2)` 同時送取消與 `GET /checkout/summary`，8 輪、每輪新訂單 → 取消恆 200、summary 不是 500、DB 為 2、保留已釋放）。紅燈步驟三支各跑 10 次。
  - `test_member_cancel_without_token_is_401`、`test_staff_member_cancel_is_403`（`admin` 與三個工作人員角色，參數化，打會員端 → 403）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_order_cancel.py tests/test_permission_matrix.py tests/test_validator_sweep.py -v --tb=short` 與三支併發各 10 次。預期紅：兩支取消路由不存在（404），所有狀態、併發與釋放測試失敗；`test_member_cancel_without_token_is_401` 也會因路由不存在回 404 而紅。存 `task-12-red.txt`，commit 總覽 `test: 手動取消（只限待付款、逾時、付款中、釋放保留、併發）🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docs/lock-order.md` §14：`lockOrder`（`orders` `FOR UPDATE`，規範第 2 位）→ `expireIfOverdue` 或 `setOrderStatus`／`releaseReservations`／`clearOrderDiscount`（例外 A），列 `file:line` 與測試名；註明付款成功通知打到已取消訂單沿用 P4 §5.5 第 7 步只記錄。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `feat: 會員與後台手動取消待付款訂單（共用 cancelOrder）🟢`；總覽 `docs: 上鎖順序新增取消訂單`。

### Task 13: 後台訂單頁、會員取消按鈕、側欄上一頁（雙審）

**Files:**
- Create: `frontend/src/views/admin/manage/ordersPage.vue`、`orderDetailPage.vue`、`e2e/test_admin_orders.py`
- Modify: `frontend/src/router/index.js`（`adminOrders`、`adminOrderDetail` 換 `component`；`personalOrder` `:126-131` 改 `redirect: { name: 'userprofile', query: { tab: 'orders' } }`）、`utils/api.js`、`views/admin/userprofilePage.vue:188-216`（訂單列加取消）與 `:522`（`router.replace` → `router.push`）、`e2e/test_member_center.py`、`e2e/test_admin_access.py`

**Interfaces:**
- Consumes：Task 11、12 的 API；退款沿用 `POST /admin/orders/:order_id/refund`。
- Produces（`api.js`）：`get_admin_orders({ statuses, keyword, dateFrom, dateTo, page = 1, limit = 20 })`、`get_admin_order(orderId)`、`post_admin_refund(orderId)`、`post_admin_cancel(orderId)`、`post_cancel_order(orderId)`（會員端）。
- Produces（頁面）：列表 `admin-order-row`（編號前 8 碼、會員、時間、`NT$<payable>`、狀態中文沿用 P5 的 `status_label`、`is_overdue` 顯示 `已逾時`；`first_item_title` 為 null 顯示 `（行程已移除）`）、狀態多選、關鍵字、日期區間、分頁；詳情 `admin-order-detail`：`payment_status === 1` 且 `can('order:refund')` → 按鈕 `退款`；`payment_status ∈ {-1,0}`、非 `is_overdue`、非 `payment_in_progress` 且 `can('order:cancel')` → `取消訂單`；兩者先 Swal 確認，成功後重新載入。會員中心訂單列：`can_continue_payment` 為 true 時多一顆 `取消訂單`（`order-cancel-button`），確認後打會員端 API、成功重新載入。

- [ ] **Step 1: 寫紅燈測試**：`e2e/test_admin_orders.py`：`test_support_cancels_member_pending_order(page, db, make_user, make_tour)`（spec §9.5）；`test_support_refunds_paid_order(page, …)`；`test_admin_orders_filter_and_paging(page, …)`；`test_refund_button_hidden_for_unpaid(page, …)`。`e2e/test_member_center.py`：`test_member_cancels_pending_order`（spec §9.5；DB 為 2）；`test_sidebar_back_returns_previous_tab`（點 `會員等級` 再點 `個人訂單查看` → `page.go_back()` → URL `tab=level`；spec §8 第 6 點）；`test_personal_order_redirects_to_orders_tab`。`e2e/test_admin_access.py`：`test_product_manager_cannot_open_orders(page, make_user)`（選單無 `admin-menu-orders`；直接開 `#/admin/manage/orders` → `**/#/admin/manage/dashboard`）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_admin_orders.py e2e/test_member_center.py e2e/test_admin_access.py -v --tb=short`。預期紅：訂單頁是佔位元件、會員訂單列沒有 `order-cancel-button`、側欄 `router.replace` 讓上一頁離開會員中心、`personalOrder` 仍是空頁；`test_product_manager_cannot_open_orders` 在 Task 4 的守衛下可能已綠（回歸測試，commit 註明）。存 `task-13-red.txt`，commit 總覽 `test: 後台訂單頁、會員取消訂單、側欄上一頁 E2E 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint 0 error。
- [ ] **Step 4: 綠燈**：`uv run pytest e2e -q`。commit frontend `feat: 後台訂單列表與詳情（退款、取消）、會員取消訂單、側欄改 push 🟢`。

## 第四批：商品

### Task 14: 商品列表、上下架、詳情讀取的錯誤（雙審）

**Files:**
- Create: `tests/test_admin_products.py`
- Modify: `backend/src/controllers/product.js:1048-1104`（`get_tourSearch`）、`:1106-1210`（`get_tourDetail`）、`:1349-1371`（`patch_tourStatus`）；`middlewares/product/index.js:296-312`（`get_tourSearch` 改 `userMessage`）；`utils/Validator/product_Validator.js:507-511`（`getTourSearch` 加 `create_date: strictDate('建立日期')`、`keyword`、分頁）；`tests/test_api_smoke.py:423-441`（GC17）、`tests/test_permission_matrix.py`（如有漂移）、`tests/test_validator_sweep.py`、`docs/lock-order.md`（新增 §15）

**Interfaces:**
- Produces（`GET /admin/product`）：列表 SQL 形狀，排序 `"建立時間" DESC, "旅遊編號"`；`create_date` 以 `("建立時間" AT TIME ZONE 'Asia/Taipei')::date = $n::date`（spec §6.1 第 12 點）；`keyword` 改用 `escapeLike`（`"旅遊名稱" ILIKE $k ESCAPE '\' OR "旅遊描述" ILIKE $k ESCAPE '\'`）；`dbdata = { data, total }`。
- Produces（`GET /admin/product/:tour_id`）：`food.link_url` 改讀 `restaurant.website_url`（第 7 點）；`food.menu = [{ restaurant_menu_id, name, price, description }]`（`ORDER BY created_at, restaurant_menu_id`）；`hotel.rooms[]` 多 `hotel_room_id`（`ORDER BY created_at, hotel_room_id`）；營業時間查詢加 `ORDER BY week, business_hours`（spec §6.2 第 5 點）。**順序穩定的前提**：Task 15 整份取代與新增房型時，INSERT 依送入順序逐筆執行，`created_at` 寫 `clock_timestamp()`（不用預設的 `now()`，同一交易內 `now()` 相同，排序會退回隨機的 UUID），所以讀回的菜單與新房型順序等於送入順序。其餘形狀不變。
- Produces（`PATCH /admin/product/status`）：單一交易：`SELECT tour_id FROM tour WHERE tour_id = ANY($1) ORDER BY tour_id FOR UPDATE` → `UPDATE tour SET status = $2, updated_at = now() WHERE tour_id = ANY($1)` → `COMMIT`；訊息依共用約定（第 9 點）。`docs/lock-order.md` **本 Task 新增 §15「`tour` 與子表」**，先寫上下架這條（與刪除同樣以 `ORDER BY tour_id` 鎖 `tour`），Task 15、16 再補編輯與刪除。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_admin_products.py`；行程一律 `make_tour`）：`test_list_has_total_and_stable_order`（3 個標題含專屬關鍵字的 `make_tour`，以 DB 設相同 `created_at`，`keyword` 隔離 → `total == 3`、依 `旅遊編號`、兩頁不重複不遺漏）；`test_list_keyword_percent_is_literal`（S8）；**Review Focus 2** `test_admin_products_page_past_end_keeps_total`；`test_list_create_date_matches_day`（第 12 點：以 DB 設 `created_at` 為當天 10:00，加 `keyword` 隔離 → `create_date=<該日>` 查得到）；**Review Focus 4** `test_admin_products_create_date_uses_taipei_day`；`test_status_unpublish_message`（`tour_status: "2"` → `下架成功`、DB 為 2）；`test_status_publish_message`；`test_status_is_atomic`（兩個 id 中一個不存在 → 404 且另一個不變；回歸測試）；`test_detail_food_link_url`（以 `dbfactory.insert` 建 restaurant `website_url` → `food.link_url` 相同）；`test_detail_has_menu_and_room_ids`。改 `test_api_smoke.py::test_admin_product_empty_result`（`data == []`、`total == 0`）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_products.py tests/test_api_smoke.py -v --tb=short`。預期紅：列表回陣列沒有 `total`、`create_date` 等值比對查不到、`%` 被當萬用字元、下架回「上架成功」、`food.link_url` 為 undefined、沒有 `menu` 與 `hotel_room_id`、改過的 `test_admin_product_empty_result`。存 `task-14-red.txt`，commit 總覽 `test: 商品列表總數與日期、上下架訊息、詳情菜單與房型編號 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `fix: 商品列表總數、建立日期比對、上下架交易與訊息、詳情回傳菜單與房型編號 🟢`；總覽 `docs: 上鎖順序新增 tour（上下架）`。

### Task 15: 編輯商品 PATCH /:tour_id 改寫（雙審）

**Files:**
- Modify: `backend/src/controllers/product.js:1213-1346`（`patch_tourInfo` 整段改寫）、`middlewares/product/index.js:333-440`（`patch_admin_tourDetail`）、`utils/Validator/product_Validator.js`（新增 `updateProductSchema`）、`tests/test_product_routes.py:60-77`（GC17）、`tests/test_admin_products.py`、`tests/test_permission_matrix.py`（`product.patch` 漂移）、`tests/test_validator_sweep.py`、`docs/lock-order.md`（§15 補編輯）

**Interfaces:**
- Produces（`updateProductSchema`）：以 `createProductSchema`（`product_Validator.js:452-494`，圖片為網址）為底，去掉 `product_status`（出現就 400，第 1 點），`product_hotel.rooms[]` 多選填 `hotel_room_id`（UUID）且 `room_count` 允許 0（spec §13 第 3 點）。**PATCH body 欄位名與 POST 相同**（扁平 `product_*`＋`product_detail`／`product_restaurant`／`product_hotel`，spec §6.2 第 1 點；範圍見發現 P3）。
- Produces（**詳情 GET → PATCH／POST 欄位對照**，前端 Task 18 與 `test_patch_round_trip_from_detail` 共用；`status` 不送）：

  | 詳情 GET（`dbdata`） | PATCH／POST 欄位 |
  |---|---|
  | `tour_product.type`、`.item` | `product_type`、`product_item`（PATCH 必須等於現值） |
  | `tour_product.title`、`.slogan`、`.description`、`.notice` | `product_name`、`product_slogan`、`product_description`、`product_notice` |
  | `tour_product.price`、`.days` | `product_price`、`product_days` |
  | `tour_product.tour_start_date`、`.tour_end_date` | `product_start_date`、`product_end_date` |
  | `tour_product.country`、`.region`、`.address` | `product_country`、`product_region`、`product_address` |
  | `tour_product.google_map_url`、`.calendar_url` | `product_google_map_url`、`product_calendar_url` |
  | `tour_product.preference1`～`3` | `product_preference1`～`3` |
  | `tour_product.cover_image`、`.img1`～`img6`、`.img1_desc`～`img6_desc` | `product_cover_image`、`product_img1`～`6`（PATCH 為網址）、`product_img1_desc`～`6_desc` |
  | `travel.features[i].img_url`、`.description`（i = 0..2）、`travel.itinerary` | `product_detail.feature_img{i+1}`、`feature_desc{i+1}`、`itinerary` |
  | `food.max_people_per_day`、`.description`、`.link_url` | `product_restaurant.reservation_limit`、`website_info`、`website_url` |
  | `food.open_times = { <week>: [<hours>…] }` | `product_restaurant.business_hours_list = [{ week, business_hours }]`（依 week、陣列順序攤平） |
  | `food.menu[]`（`restaurant_menu_id` 丟掉） | `product_restaurant.menu_items = [{ name, price, description }]` |
  | `hotel.services.facility_desc`／`food_desc`／`room_desc`／`leisure_desc`／`traffic_desc`／`other_desc` | `product_hotel` 同名六欄 |
  | `hotel.rooms[] = { hotel_room_id, title, capacity, room_count, image, image_desc }` | `product_hotel.rooms[]` 同名（保留 `hotel_room_id`；`title` 不可改） |
  | `tour_product.status`、`.tour_id`、`.created_at`、`.updated_at` | 不送 |

- Produces（middleware）：`userMessage`；缺 body 一律 400（第 8 點）。
- Produces（controller，單一交易，spec §6.2）：`BEGIN` → `SELECT type, item FROM tour WHERE tour_id = $1 FOR UPDATE`（無 → 404 `查無此項目`）→ `product_type`／`product_item` 與現值不同 → 400 `「大分類」與「小分類」不可修改` → UPDATE `tour`（**不動 `status`**）→ 子資料只允許與 `item` 對應的那一個（travel／spot：`product_detail`；food：`product_restaurant`；hotel：`product_hotel`），不符 400 `「小分類」與填寫的內容不符`，對應的子列不存在 404 `查無此項目` → 營業時間與菜單：DELETE 該餐廳全部列再依送入順序逐筆 INSERT，`created_at = clock_timestamp()`（整份取代；順序規則見 Task 14 的 GET）→ 房型：帶 `hotel_room_id` 者先 `SELECT title FROM hotel_room WHERE hotel_room_id = $1 AND hotel_id = $2 FOR UPDATE`（無 → 404 `查無此房型`，整筆回滾），`title` 與原值不同 → 400 `既有房型的名稱不可修改`（`cart_item`／`order_item.room_type` 以文字對應 `hotel_room.title` 計算空房，改名會讓空房計算失準而超賣；spec §13 第 4 點），其餘欄位 UPDATE；不帶者 INSERT（新房型可設任意 `title`，`created_at = clock_timestamp()`）；不刪除房型（第 4 點）→ `COMMIT`、200 `更新成功`。所有查詢 `await`（第 2、3、8 點）。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_admin_products.py`；以 `dbfactory.insert` 建 food 與 hotel 行程的子資料）：`test_patch_keeps_status`（上架中的行程編輯後仍為 1，第 1 點）；`test_patch_rejects_status_field`；`test_patch_replaces_business_hours`（原本週一兩段，送週一一段、週二一段 → DB 恰好這兩列，第 2 點）；`test_patch_replaces_menu`（第 6 點）；`test_patch_updates_only_target_room`（兩個房型只改其中一個 → 另一個不變，第 3 點）；`test_patch_room_capacity_and_count_not_swapped`（`capacity=2, room_count=5` → DB 同值，第 4 點）；`test_patch_adds_room_without_id`；`test_patch_room_of_other_hotel_is_404_and_rolls_back`（tour 欄位也不變，第 6 點的交易）；`test_patch_room_count_zero_allowed`；`test_patch_existing_room_title_change_is_400`（帶 `hotel_room_id` 改 `title` → 400 `既有房型的名稱不可修改`，整筆不變）；`test_patch_new_room_any_title_ok`；`test_room_count_zero_means_no_vacancy`（房數改 0 後：`SELECT * FROM hotel_booking(<title>, <入住>, <退房>, <tour_id>)` 回 `room_count = 0`、`booking_count = 0`，沒有負數；`hotel_booking` 只做 `count`／`sum`，沒有除法（`R__views_functions.sql:531-550`），比較在 `middlewares/cart/index.js:60`、`:201` 的 `booking_count >= room_count`；以 `add_to_cart` 加該房型 → 400 `選擇的房間已無空房`，不是 500）；`test_patch_missing_body_is_400`（第 8 點，原本 500）；`test_patch_unknown_tour_is_404`；`test_patch_change_item_is_400`；`test_patch_wrong_sub_object_is_400`；`test_patch_round_trip_from_detail`（GET 詳情 → 依下方對照表轉成 POST 欄位 → PATCH → 再 GET，與第一次相同；比對時排除 `tour_product.updated_at`，菜單只比 `name`／`price`／`description` 且依序比對（`restaurant_menu_id` 整份取代後會重建，不比）；營業時間比 `open_times` 的值；房型含 `hotel_room_id` 全部比，第 5 點）；`test_patch_menu_order_follows_request`（送入 3 筆菜單 → GET 的順序與送入相同，連跑 5 次）。改 `test_product_routes.py::test_admin_patch_tour_is_reachable` 的 body 為新欄位名的錯誤 body。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_products.py tests/test_product_routes.py tests/test_permission_matrix.py tests/test_validator_sweep.py -v --tb=short`。預期紅：舊 PATCH 只認 `tour_product` 等舊欄位名，新 body 進 controller 會 500 或 400、編輯把 `status` 寫成 2、營業時間與房型的錯誤更新、沒有房型名稱檢查與交易。存 `task-15-red.txt`，commit 總覽 `test: 編輯商品不動上架狀態、營業時間與菜單整份取代、房型逐筆更新、單一交易 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docs/lock-order.md` §15「`tour` 與子表」補編輯：編輯、上下架、刪除都先 `tour` `FOR UPDATE`（多筆時 `ORDER BY tour_id`），再碰子表；`cart_item`／`order_item`／`favorite` 等 INSERT 的 FK 檢查取 `FOR KEY SHARE`，與 `FOR UPDATE` 互斥只會排隊；POST `/add`（`controllers/product.js:626-630`）是新列不競爭。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `fix: 編輯商品改為單一交易，欄位名同新增，營業時間與菜單整份取代、房型依編號更新 🟢`；總覽 `docs: 上鎖順序 tour 補編輯`。

### Task 16: 刪除規則、併發、購物車 23503（雙審）

**Files:**
- Create: `tests/test_product_delete.py`
- Modify: `backend/src/controllers/product.js:1373-1452`（`delete_tourProduct`）、`middlewares/product/index.js:479-515`（`userMessage`、移除 `console.log(error)`）、`controllers/cart.js:73-80`（catch 23503）、`controllers/collection.js:61-103`（catch 23503）、`tests/test_product_routes.py:79-89`（GC17，spec §6.3）、`docs/lock-order.md`（§9 購物車補一句、§15 補刪除）

**Interfaces:**
- Produces（`DELETE /admin/product`，spec §6.3）：`BEGIN` → `SELECT tour_id FROM tour WHERE tour_id = ANY($1) ORDER BY tour_id FOR UPDATE`（筆數不足 → 404 `查無此項目`）→ 查 `order_item`、`cart_item`、`review`、`hidden_play` 是否引用 → 任一命中 → `ROLLBACK`、409（共用約定訊息），`dbdata = { blocked: [{ tour_id, reasons: string[] }] }`，`reasons` 取表名 → 依序刪 `favorite`、`notification`、`tour_detail`、`restaurant_business`、`restaurant_menu`、`restaurant`、`hotel_room`、`hotel`、`tour` → `COMMIT`、200 `刪除成功`；23503 仍轉 409（防禦）。
- Produces（`controllers/cart.js::post_cartItem`）：`error.code === '23503' && error.constraint === 'cart_item_tour_id_fkey'` → ROLLBACK 後 404 `查無此旅遊項目`。
- Produces（`controllers/collection.js` 收藏新增，`:61-103` 的 INSERT 迴圈）：`error.code === '23503' && error.constraint === 'favorite_tour_id_fkey'` → 404 `查無此旅遊項目`（spec §13 第 5 點）。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_product_delete.py`）
  - 擋：`test_delete_blocked_by(api, db, make_user, make_tour, table)`（parametrize `order_item`（`make_order`）、`cart_item`（`add_to_cart`）、`review`、`hidden_play`（`dbfactory.insert`）→ 409、`blocked[0].reasons == [table]`、行程與子資料都在）。
  - 可刪：`test_delete_removes_all_children`（food 行程含營業時間、菜單，hotel 行程含房型，各加 `favorite` 與 `notification` → 200、所有相關表 0 列）；`test_delete_tour_without_children_really_deletes`（取代 `test_product_routes.py:79-89` 的斷言：`tour` 真的不見）；`test_delete_batch_all_or_nothing`（兩個行程其中一個有購物車 → 409、兩個都在）。
  - 併發（spec §6.3 兩種先後）：`test_cart_first_then_delete_is_409`（holder：以 DB 在自己的交易 INSERT 該會員的 `cart`／`cart_item` 不提交 → 背景送 DELETE → `wait_until_blocked_by` → holder commit → 409、行程仍在）；`test_delete_first_then_cart_is_404`（holder：`SELECT … FROM tour WHERE tour_id = $1 FOR UPDATE` 後刪子資料與 `tour` 不提交 → 背景送 `add_to_cart` → `wait_until_blocked_by` → holder commit → 購物車回 404 `查無此旅遊項目`、不是 500）；**Review Focus 1** `test_delete_first_then_favorite_is_404`（同一個 holder 寫法，背景送收藏 POST → holder commit → 404 `查無此旅遊項目`、`favorite` 0 列）。三支紅燈步驟各跑 10 次。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_product_delete.py tests/test_product_routes.py -v --tb=short` 與併發各 10 次。預期紅：被 `order_item`／`cart_item` 等引用時目前撞 FK 回 500 而不是 409、沒有子表的行程回 200 但沒刪、批次部分刪除、購物車與收藏的競爭回 500。存 `task-16-red.txt`，commit 總覽 `test: 刪除商品被引用時 409、可刪時整筆刪除、與加入購物車的兩種先後 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docs/lock-order.md` §9 加「加入購物車與刪除商品競爭時 23503 轉 404（P6a）」、§11 收藏加同一句，§15 補刪除路徑的 `file:line` 與三支測試。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `fix: 刪除商品改為單一交易，被訂單、購物車、評論、秘境分享引用時 409；加入購物車與收藏遇行程已刪除回 404 🟢`；總覽 `docs: 上鎖順序記錄刪除商品與購物車競爭`。

### Task 17: 圖片上傳 API 與上傳設定（雙審）

**Files:**
- Modify: `backend/src/middlewares/product/index.js:13-28`（`files: 10`、註解改「最多 10 張」，第 11 點）、`:51-56`（codeMap：先對照 `backend/node_modules/multer/lib/multer-error.js` 的實際錯誤碼，`files` 上限的訊息改成 10 張，不存在的碼移除）、新增 `productImagesUpload()`；`controllers/product.js`（新增 `post_productImages`）；`routes/product_admin.js`（`router.post('/images', auth, requirePermission('product:write'), mw.productImagesUpload(), controller.post_productImages)`，宣告在 `/:tour_id` 之前）
- Modify: `tests/test_admin_products.py`、`tests/test_permission_matrix.py`（`product.images` 列；`test_upload_guard_runs_before_multer` 加此路徑）

**Interfaces:**
- Produces（`productImagesUpload()`）：`upload.array('images', 10)` 同一個 multer 設定（memoryStorage、5MB、`image/*`）；計畫只釘可觀察的結果：第 11 張 → 400 `一次最多上傳 10 張圖片`（對應哪個 multer 錯誤碼由實作者查原始碼對照）；沒有檔案 → 400 `請選擇要上傳的圖片`。
- Produces（`post_productImages`）：逐張 `storage.upload(file.buffer, 'products/images/<ISO>-<i>-<originalname>', file.mimetype)`（i 為本次請求的序號，從 0 起算；originalname 經 controller 清理）（`utils/storage`），201 `上傳成功`、`dbdata = [{ url }]`（順序同上傳順序）。

- [ ] **Step 1: 寫紅燈測試**：`test_upload_images_returns_urls`（兩張 PNG → 201、兩個網址 `GET` 都 200 且內容相同）；`test_upload_11_images_is_400`；`test_upload_6mb_is_400`；`test_upload_non_image_is_400`；`test_upload_without_files_is_400`；`test_add_product_extra_file_is_400`（回歸測試：`/add` 在 10 個欄位之外多送一個檔 → 400；第 11 點是設定與註解一致；`fields` 各 `maxCount: 1` 時 `files` 上限能否單獨觸發，由實作者對照 multer 原始碼確認，能觸發就補一支「11 個檔 → 400」的測試，不能就在 ledger 照實記錄、由審查確認 `files: 10` 與註解相符）。矩陣：加 `product.images`（探測不帶檔案，`passed=400`），上傳守衛測試加此路徑。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_products.py tests/test_permission_matrix.py -k "upload or images or matrix" -v --tb=short`。預期紅：`/product/images` 不存在（`/:tour_id` 以外的 POST 回 404）、矩陣涵蓋測試與 `product.images` 列；`test_add_product_extra_file_is_400` 為回歸測試。存 `task-17-red.txt`，commit 總覽 `test: 商品圖片上傳 API、上傳數量上限 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`。commit backend `feat: 商品圖片上傳 API；新增商品的檔案上限改為 10 🟢`。

### Task 18: 後台商品頁與 P6a 主線 E2E（雙審）

**Files:**
- Create: `frontend/src/views/admin/manage/productsPage.vue`、`productFormPage.vue`、`e2e/test_admin_products.py`、`e2e/fixtures/tour.png`（小 PNG）
- Modify: `frontend/src/router/index.js`（`adminProducts`、`adminProductNew`、`adminProductEdit` 換 `component`）、`utils/api.js`

**Interfaces:**
- Consumes：Task 14–17 的 API；**Task 15 的「詳情 GET → PATCH／POST 欄位對照」表**（編輯頁回填與送出都照它）；`POST /admin/product/add` 的 multipart 欄位（10 個圖片欄位＋`product_*`＋JSON 字串的 `product_detail`／`product_restaurant`／`product_hotel`，`middlewares/product/index.js:227-242`）。
- Produces（`api.js`）：`get_admin_products({ status, keyword, createDate, page = 1, limit = 20 })`、`get_admin_product(tourId)`、`post_admin_product(formData: FormData)`、`patch_admin_product(tourId, body)`、`patch_admin_product_status(tourIds, status: '1' | '2')`、`delete_admin_products(tourIds)`、`upload_product_images(files: File[]) -> Promise<Array<{ url }>>`。
- Produces（頁面）：列表 `admin-product-row`（勾選框、標題、狀態、價錢、建立日期），篩選、分頁；`can('product:write')` 時顯示 `新增行程`、`上架`、`下架`、`刪除`、`編輯`；刪除 409 時 Swal 顯示被擋的行程與原因並提示改用下架。`productFormPage.vue` 新增與編輯共用：依 `product_item` 顯示行程／餐廳／飯店子表單；新增送 multipart；編輯先把 GET 詳情轉成 POST 欄位名，換圖時先 `upload_product_images` 拿網址再 PATCH。

- [ ] **Step 1: 寫紅燈測試**（`e2e/test_admin_products.py`）：**`test_p6a_main_flow(page, browser, db, make_user)`**（spec §0：`product_manager` 登入 → 新增行程（標題 `p3-` 前綴、10 張圖片用 `e2e/fixtures/tour.png`、狀態上架）→ 前台 `/search` 以標題搜尋看得到 → 會員（新 context）加入購物車、結帳、mock `付款成功` → `support`（新 context）在後台訂單列表以會員 email 搜尋到該單 → 詳情 `退款` → 會員 `?tab=orders` 該筆 `已退款`；teardown 以 `delete_tour` 與 `delete_user` 清除，上傳檔留在 volume 不影響其他測試）；`test_edit_product_keeps_status_and_replaces_image(page, …)`；`test_edit_without_changes_keeps_detail(page, db, make_user, make_tour)`（spec §13 第 3 點：以 `dbfactory.insert` 建含 3 筆菜單的 food 行程 → 開編輯頁、不改任何欄位直接 `儲存` → 前後兩次 `GET /admin/product/:tour_id` 的回應相同（排除規則同 Task 15 的 `test_patch_round_trip_from_detail`：不比 `tour_product.updated_at` 與 `restaurant_menu_id`，菜單依序比 `name`／`price`／`description`）、`tour.status` 不變）；`test_delete_blocked_product_shows_reason(page, …)`；`test_support_sees_products_read_only(page, …)`（無 `新增行程`、`刪除`）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_admin_products.py -v --tb=short`。預期紅：商品頁是佔位元件，主線在後台新增行程那一步就失敗。存 `task-18-red.txt`，commit 總覽 `test: 後台商品頁與 P6a 主線 E2E 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint 0 error。
- [ ] **Step 4: 綠燈**：`scripts/ci.sh` 全綠。commit frontend `feat: 後台商品列表、新增、編輯（含圖片上傳）、批次上下架與刪除 🟢`；總覽 `test: P6a 主線 E2E 圖片素材`。

## 收尾

### Task 19: 乾淨環境連跑兩次（單審；非 TDD）

**Files:**
- Create: `docs/reports/evidence/phase-6a/task-19-clean-ci.txt`

- [ ] **Step 1**：⛔ 請使用者執行 `! docker compose down -v`。
- [ ] **Step 2**：`scripts/ci.sh` 連跑兩次（第 2 次保留 volume），每次記錄 passed／xfailed／skipped、耗時、exit code；原始摘要存 evidence。任何一次不是全綠 ⛔ 停下回報，不得重跑到綠為止。
- [ ] **Step 3**：矩陣結果：`uv run pytest tests/test_permission_matrix.py -q --junitxml=docs/reports/evidence/phase-6a/matrix.xml`，xml 內含每格的 `status` property（Task 2 的 `record_property`）。
- [ ] **Step 4: Commit**（總覽）：`docs: P6a 乾淨環境連跑兩次結果與矩陣 junit`。

### Task 20: P6a 報告、上鎖順序與契約核對、README（雙審；非 TDD）

**Files:**
- Create: `docs/reports/phase-6a.md`
- Modify: `docs/lock-order.md`、`docs/db-contract.md`、`README.md`

- [ ] **Step 1: 上鎖順序全面核對**：以 backend `phase-6a` HEAD 重跑 Task 0 Step 3，更新頂端核對 commit 與所有 `file:line`；確認 §12–§15 與 §9、§10、「共同前提」的 P6a 修改都在，「對應的測試」列出本階段新增的併發測試。
- [ ] **Step 2: 契約收尾**：確認 Task 1、8、10 的改動在，`user.role`、`orders.discount_type`、admin 路由相關段落的過期行號更新（GC15）。
- [ ] **Step 3: 報告初稿** `docs/reports/phase-6a.md`，格式比照 `phase-5.md`：標頭（日期、三個 repo 起點與分支最後 commit；tag 與 CI run 留「待主對話合併後補」）；§0 摘要表（測試數 959 → Task 19 實跑數）；§1 每個問題：現象 → 根因與行號（`phase-5` tag 的行號）→ 紅燈 evidence → 修正 → 綠燈（spec §6.1 十二點逐點、取消、換角色、解除綁定、無折扣 NULL）；§1 另列「必須修改的既有測試」（GC17：`test_product_routes.py:41,60-77,79-89`、`test_api_smoke.py:434-441`、`test_trade_checkout.py:432,591,818`、`test_seed.py` 的 `ORDERS` 與 `SEED_COUNTS`、`test_migrations.py:16`、Task 8 的 `tests/test_build_seed.py` 與 `tests/db_contract.py`、Task 5 的 `test_permission_matrix.py` 漂移列）、「計畫階段發現」P1–P8 的裁決與處理，以及 `p6b=True` 的矩陣格；§2 **權限矩陣結果表**：列＝`ENDPOINTS`（31 支）、欄＝五個角色，格內為 `matrix.xml` 的實際狀態碼（以一段不 commit 的 `uv run python -` 讀 xml 產生 Markdown 表，指令寫在報告），附 401 一欄；§3 測試分層與數量；§4 操作指南（seed 工作人員帳號、各角色看得到的選單）；附錄 A 變更檔案；附錄 B 已知限制（P6b 範圍、`p6b=True` 的端點）。**⛔ 停下請使用者審閱。**
- [ ] **Step 4: README**：版本對照表加 `| P6a 後台核心 | phase-6a | phase-6a | [phase-6a.md](docs/reports/phase-6a.md) |`。
- [ ] **Step 5: final whole-branch review**：reviewer-opus＋reviewer-fable 平行審三個 repo 的 `phase-6a`，處理 Critical／Important 後依 GC3 修正。
- [ ] **Step 6: Commit**（總覽）：`docs: P6a 報告、上鎖順序核對、契約收尾、README 版本對照`。合併、tag、push 不在本計畫內。

---

## Self-Review（起草時自查）

- **Spec 覆蓋**：§2 → Task 1；§3.1 → Task 1（CHECK）、Task 8（seed 的無折扣）、Task 10（V8 與寫入點，P2）；§3.2–§3.3 → Task 2；§3.4 → Task 3、4；§4.1 → Task 5；§4.2 → Task 6；§5.1 → Task 11；§5.2 → Task 12；§5.3 → Task 2（矩陣含 support 退款）、Task 13；§6.1 第 1–6、8 點 → Task 15，第 7、9、12 點 → Task 14，第 10 點 → Task 16，第 11 點 → Task 17；§6.2 → Task 14、15；§6.3 → Task 16；§6.4 → Task 14；§6.5 → Task 17；§7.1–§7.2 → Task 4、9、13、18；§7.3 → Task 13；§8 第 1 點 → Task 12、13，第 2 點 → Task 10，第 3 點 → Task 7，第 4 點 → Task 11，第 5 點 → Task 12，第 6 點 → Task 13，第 7 點 → Task 4，第 8 點 → 各 Task 與 Task 20；§9.1 → Task 2；§9.2 → Task 1、6；§9.3 → Task 11、12；§9.4 → Task 14–17；§9.5 → Task 4、9、13、18；§9.6 → Task 8；spec §13 → 各對應 Task；§10–§11 → GC、Task 19、20。
- **型別一致**：`permissionsOf`、`requirePermission`、`changeRoles(client, operatorId, userIds, role)`、`cancelOrder(client, orderId, userId)`、`wait_until_blocked_by(db, holder_pid, timeout)`、`escapeLike`、`orderColumns`／`baseFields` 在各 Task 的名稱一致。
- **沒把握的地方**：Task 0 探測若遇 500 的處理（Step 5）、multer 錯誤碼與 `files` 上限（Task 17）、讀 router `.stack` 的寫法與 require controllers 的副作用（Task 2）、PG 在 READ COMMITTED 下 `FOR UPDATE` 等待後重新評估 `WHERE role = 'admin'`（Task 6 的鎖內測試依賴它），都要在對應 Task 實測。

## 計畫階段發現與裁決（2026-11-27 主對話裁決）

改到 spec 規則的裁決，已寫進 spec §13（括號內為 spec §13 的條號）。

| # | 發現 | 證據 | 裁決與計畫的處理 |
|---|---|---|---|
| **P1** | 「admin 不能歸零」的測試在現有環境寫不出來：seed 的 bob 是唯讀 admin，DB 永遠至少一位 admin；循序情境下 409 走不到（只有 admin 能改角色、改自己先 400）；且 spec 流程在鎖內沒有確認操作者自己仍是 admin，已被降級者的請求仍會生效。 | `tests/test_seed.py:55`；spec §4.2、§9.2 | **不開 seed 唯讀例外。** 鎖內多檢查「操作者仍在被鎖住的 admin 列中」，否則 403；加上「不能改自己」，歸零在結構上不可能，**409 分支與 spec §9.2「只剩一位 admin → 409」測試刪除**，不用 `node -e`。併發測試改為兩個 `make_user(role="admin")` 互相降級 → 一個 200、一個 403、恰好一位仍是 admin；另加三人情境以 holder 讓請求卡在 `requirePermission` 之後、鎖之前再降級（Task 6；§13 第 1 點）。 |
| **P2** | 無折扣 NULL：Flyway 先跑 versioned 再跑 `R__seed`，V7 的轉換對乾淨 volume 的 seed 無效；`extra_seed.sql` 有 13 筆 `'none'`；已套用的 versioned migration 不能再改。 | `db/seed-build/extra_seed.sql`；寫入點 `controllers/discounts.js:128`、`utils/trade.js:344`（以 `:298` 的 `type` 寫入）；讀取點 `utils/trade.js:64,83`、`controllers/checkout.js:176,216,281` | **同意**：V7（角色 CHECK，Task 1）／V8（無折扣，Task 10）拆開；seed 來源併入 Task 8 一次改完、只 `down -v` 一次；`computePayable` 的 `'none'` 輸出不變。補查：`R__views_functions.sql` 與 `tests/db_contract.py` 沒有比對 `'none'`；測試內比對 DB 值的只有 `tests/test_trade_checkout.py:310`（`_order_discount`，用在 `:432,591,818`）與 `tests/test_seed.py` 的 `ORDERS`。**新發現**：`controllers/checkout.js:281` 直接輸出 DB 值，原本回 `'none'` 的情境會改回 `null`；前端 `pay.vue:197-208` 不受影響、`test_trade_checkout.py:844` 已斷言 `null`，計畫不加轉換，請主對話確認（§13 第 2 點）。 |
| **P3** | §6.2「欄位名統一成 POST 的版本」範圍不明。 | `controllers/product.js:612-819`、`:1213-1346`；`product_Validator.js:281-308,452-494` | **接受預設**：整個 PATCH body 用 POST 欄位名，`room_count` 允許 0，大小分類不可改；另加 E2E「不改任何欄位直接存，詳情前後相同、status 不變」（Task 15、18；§13 第 3 點）。 |
| **P4** | 房型沒有 FK，但 `cart_item`／`order_item.room_type` 以文字對應 `hotel_room.title` 計算空房。 | `R__views_functions.sql:538,548`；`middlewares/cart/index.js:49-62` | **擋**：既有房型（帶 `hotel_room_id`）的 `title` 不可改，與原值不同 → 400；新房型可設 `title`。確認房數 0：`hotel_booking` 只有 `count`／`sum`、沒有除法，比較在 `middlewares/cart/index.js:60,201`，房數 0 即「已無空房」，寫進 Task 15 的測試（§13 第 4 點）。主對話與起草時 grep 都確認沒有 FK 指向 `hotel_room`、`restaurant_menu`。 |
| **P5** | 刪除行程與收藏競爭會 500。 | `controllers/collection.js:61-103` | **修**：收藏 INSERT 撞 23503 → 404，用 holder 手法測，歸入 Task 16（Review Focus 1；§13 第 5 點）。訊息沿用該端點既有的 `查無此旅遊項目`，**不是**主對話訊息中的「查無此行程」，理由是同一端點對「行程不存在」不應回兩種文字；請確認。 |
| **P6** | P5 附錄 B「會員訂單列表沒有 tie-break」已不成立。 | `controllers/orders.js:57,61,115` | **接受**：只修 `COUNT` 與 `payments` 排序（Task 11）。 |
| **P7** | ~~`user_coupon` 沒有 `(user_id, coupon_id)` 唯一約束~~ | V1 `:420` 有 `UNIQUE (user_id, coupon_id)` | **不成立（起草時誤判：只 grep 了 V5、V6）**。Task 7 改為鎖住唯一的那一列，要求 `status = 0` 且 `order_id IS NULL`，否則 409；多列邏輯與測試已刪除。連帶更正：`controllers/coupon.js:209` 的 `ON CONFLICT DO NOTHING` 有這個唯一約束可用，不是「只對主鍵有效」。 |
| **P8** | 新增索引。 | — | **接受**：不新增。 |
| 不確定點 1 | 矩陣探測值可能遇到 500。 | — | 探測只能停在 400、404 或唯讀 200，不得把 500 寫成預期值；找不到的端點 `passed = None`、`p6b = True`，只斷言不是 401／403（Task 0、2；§13 第 8 點）。 |
| 不確定點 3 | router 涵蓋測試要不要從 pytest 呼叫 Node。 | 前例：`tests/test_validator_sweep.py:93-100`、`tests/test_trade_checkout.py:271-274` 都以 `subprocess` 執行 `docker compose exec -T backend node -e` | 有前例，維持 Node 讀四個 router 的 `.stack`（不 require `server.js`）。 |

### 「不存在／沒有」類結論重新查證（P7 之後逐條補證據）

| 結論 | 證據 | 結果 |
|---|---|---|
| 沒有 FK 指向 `hotel_room`、`restaurant_menu` | `grep -rn "REFERENCES \"hotel_room\"\|REFERENCES \"restaurant_menu\"\|REFERENCES hotel_room\|REFERENCES restaurant_menu" backend/migrations` 0 筆；V1 全部 30 個 `REFERENCES` 中指向 tour 系的是 `:120,134,148,162,180,197,214,264,302,342,359,389` | 成立 |
| 指向 `tour` 的表只有 spec §6.3 那 9 張 | 同上 12 行，V2–V6 沒有 `REFERENCES` | 成立 |
| `user_coupon` 沒有唯一約束 | V1 `:420` | **不成立**，已更正（P7） |
| 註冊不簽發 token | `signLoginToken(` 只在 `controllers/userinfo.js:106`（Email 登入）、`:233`（Google 登入） | 成立 |
| `createProductSchema` 沒人用 | `grep -rn "createProductSchema\b" backend/src` 只有定義與 `product_Validator.js:726` 的匯出 | 成立 |
| 沒有前端在用 PATCH 商品 | `grep -rn "admin/product" frontend/src` 0 筆 | 成立 |
| `R__views_functions.sql` 沒有比對 `'none'` | `grep -n "none\|discount_type" backend/migrations/R__views_functions.sql` 0 筆 | 成立 |
| 評論、秘境分享要先買過，刪除時不會競爭 | `middlewares/product/index.js:556,589` 的 `hasPurchased` | 成立（有 `order_item` 時刪除一定 409） |
| `hotel_booking` 沒有除法 | `R__views_functions.sql:531-550` 只有 `count(*)`、`sum(hr.room_count)`、`COALESCE` | 成立 |
| 沒有從 pytest 呼叫 Node 的前例 | `tests/test_validator_sweep.py:93-100`、`tests/test_trade_checkout.py:271-274` | **不成立**（起草時未下此結論，主對話詢問後查證有前例） |
| `authRole('admin')` 共 27 處 | grep 28 行，其中 `routes/product_admin.js:15` 是註解 | 成立（Task 0 (a) 已註明） |

其他由計畫決定、未改 spec 規則的事項（審閱時可推翻）：取消成功訊息 `訂單已取消`、解除綁定 409 訊息、商品各訊息、改既有房型名稱的 400 訊息、圖片上傳 201 與儲存路徑、`/admin/manage/role` 改導向會員頁、工作人員登入後導向後台首頁、矩陣探測請求的選法與漂移規則、日期篩選以台北日曆日為準。
