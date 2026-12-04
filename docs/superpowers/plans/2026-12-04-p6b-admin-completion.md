# P6b 後台補齊 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> 狀態：**草稿，待使用者審閱**。執行方式已定：subagent-driven（每個 Task 由 implementer 實作、reviewer 審查、使用者逐 Task 確認）。
>
> **⛔ 計畫內只有一次 `docker compose down -v`：Task 19（乾淨環境），由使用者自己執行。整分支 final review 與其修正（Task 18）排在乾淨環境之前；乾淨環境之後只剩報告定稿與手動走查紀錄（Task 20），若走查發現必須改程式，⛔ 由使用者決定是否再 `down -v`。** seed 不改；V9–V12 都是新增版號，`docker compose run --rm flyway` 即可套用。

**Goal:** 補齊後台的促銷、優惠券、異動通知、網站管理（FAQ）、客服回覆五個區塊：修好三支舊 API 並各做一個後台頁，新增 FAQ 的後台管理與前台公開頁，新增「會員送出問題 → 後台回覆 → 寄信」流程，並收掉 P6a 報告指定的待辦；最後寫 P6b 報告。

**Architecture:** DB 以 V9（`notification` 的 type CHECK 與 `(tour_id, type)` 唯一）、V10（`coupon.code` 唯一）、V11（`faq` 表與初始 7 筆）、V12（`service_ticket` 表）四支 migration 加約束與新表；`tour_base` 視圖不動。後端：促銷與異動的所有 `notification` 寫入改成「交易內先依 `tour_id` 對 `tour` 取 `FOR KEY SHARE`、再只動自己 type 的列」（與刪除商品互斥；notification 多列互等因此在結構上消除，仍為推定，未以 GC21 測試證明）；優惠券改金額依 `user_coupon` 狀態擋；新增 `routes/faq.js`（公開）、`routes/faq_admin.js`、`routes/service.js`（會員）、`routes/service_admin.js` 四個 router 與 `utils/serviceTicket.js`（回覆與重寄，COMMIT 之後才寄信）、`utils/html.js`（信件跳脫）。前端新增促銷、異動通知、優惠券三個後台頁，改寫 `websiteSetting.vue`（FAQ 管理）與 `serviceSetting.vue`（客服回覆），新增前台 `/faq` 與會員中心「聯絡客服」分頁；API 回 403 時重取權限。

**Tech Stack:** Express 4.21 + raw `pg` + Joi 17 + nodemailer（既有）、PostgreSQL 15、Flyway 10.20.1、Vue 3 + vue-router（hash）+ axios + Bootstrap 5 + sweetalert2、Python 3.13 / uv / pytest 8.3.3 / requests / psycopg 3.2.3 / pytest-playwright 0.5.2；Mailpit v1.20。**不新增任何套件。**

**Spec:** `docs/superpowers/specs/2026-12-04-p6b-admin-completion-design.md`（以下稱「spec」）。前一階段 `docs/reports/phase-6a.md`（「P6a 報告」，待辦見附錄 B.1、B.2）與 `docs/superpowers/specs/2026-11-27-p6a-admin-core-design.md`（「P6a spec」）。上鎖順序 `docs/lock-order.md`。契約 `docs/db-contract.md`。格式範本 `docs/superpowers/plans/2026-11-27-p6a-admin-core.md`（「P6a 計畫」）。

**Repo 結構**：總覽 repo 根目錄下 `backend/`、`frontend/` 是兩個獨立的 git repo；測試在總覽的 `tests/`（API／DB）與 `e2e/`（Playwright）。起草基準：總覽 `0b62ef7`（`main`）、backend `fcf2ef5`（`main`）、frontend `250b65e`（`dev`）。本計畫的 `file:line` 以此為準；前面的 Task 改過同一檔案後，以函式名或引用的文字為錨點。

## Global Constraints

GC1–GC21 沿用 P6a 計畫的同號條目，以下是 P6b 版本（改動處已改寫）；GC22 起為 P6b 新增。

1. **分支**：三個 repo 都開 `phase-6b`（總覽與 backend 從 `main`，frontend 從 `dev`）；`refs.env` 改 `BACKEND_REF=phase-6b`、`FRONTEND_REF=phase-6b`（Task 0）。每個 Task 的 Commit 寫明 repo。
2. **代理不 push、不合併、不打 tag**；由主對話另外詢問使用者。`phase-6b` 同時是分支名與 tag 名，推送時要寫 `refs/heads/phase-6b`。
3. **commit 規則**：紅燈測試單獨 commit（`test: … 🔴`，總覽），修正另一個 commit（`fix:／feat: … 🟢`，backend 或 frontend；migration 在 backend，測試與文件在總覽）。紅燈 commit 的訊息內**列出紅燈階段就已綠的測試名**（回歸測試），並註明原因。紅燈輸出存 `docs/reports/evidence/phase-6b/task-N-red.txt`（多段 `task-N-red-<主題>.txt`），存檔前 `sed "s#$PWD/##g; s#$PWD#.#g"`，用 `--tb=short`。每個 commit 訊息結尾兩行：
   `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`
   `Claude-Session: https://claude.ai/code/session_016yMmu41tQG8hL3p8Bkb5R7`
4. **TDD 例外**：Task 0（查證）、Task 18（整分支審查與文件核對；審查要求的程式修正仍走紅綠）、Task 19（乾淨環境）、Task 20（報告定稿與走查紀錄）。Task 4 為「既有防禦分支補測試」，紅燈階段預期即綠，以突變驗證取代紅燈（GC23）。
5. 只用明確路徑 `git add`；`.claude/`、`.superpowers/` 不 commit。ledger 在 `.superpowers/sdd/2026-12-04-p6b-admin-completion/`。
6. 指令在 `/home/nohungry/project/tripeasy` 執行。服務 `docker compose up -d --build`；加 migration 後 `docker compose run --rm flyway`；改後端程式後 `docker compose up -d --build --wait backend`。前端 eslint 一律 `docker compose exec -T frontend npx --no-install eslint <檔案>`。
7. **`docker compose down -v` 由使用者執行**，本階段只有 Task 19 一次；agent 需要時 ⛔ 停下，請使用者自己輸入 `! docker compose down -v`。
8. **不新增套件**（backend、frontend、Python）。**`.env` 不可修改**（`backend/.env.example` 可改，Task 16）。
9. **seed 帳號唯讀**（alice／bob／carol 與 pm／marketing／support）：不得用於任何寫入。**V11 帶進來的 7 筆 FAQ 同樣唯讀**：測試只改自己建立、`category` 以 `p6b-` 開頭的 FAQ。需要寫入的測試一律 `make_user(role=...)`。
10. **權限只認後端**：後台路由順序固定 `auth → requirePermission → validator middleware → controller`；會員端新路由 `auth → authRole('User') → validator → controller`；公開路由（`GET /api/v1/faq`）不掛 `auth`。
11. **驗證訊息**：本階段**新增或修改的每一個 middleware**（`middlewares/promotion`、`middlewares/coupon` 全檔，`middlewares/admin/index.js` 的 `get_Changeinfo`、`post_Changeinfo`、`patch_Changeinfo`、`delete_Changeinfo`、`get_userCoupon`、`delete_userCoupon`，`getAdminOrders`，新的 `middlewares/faq`、`middlewares/service`）一律以 `utils/Validator/joiMessage.js::userMessage()` 取訊息，同一個 Task 把 schema 加進 `tests/test_validator_sweep.py` 的 `SWEEP_JS` targets、把 middleware 加進 `test_middlewares_read_joi_errors_only_through_user_message` 的 parametrize。訊息逐字取自「共用約定 · 訊息」，不含參數名、不含 ASCII `"`。`middlewares/admin/index.js` 的 `:36`、`:120`、`:407` 不動（spec §9 B.2 #18）。
12. **應付金額只有一個實作**：`utils/trade.js::computePayable`，`trade.js` 不改（spec §4.3）。
13. **上鎖順序**以 `docs/lock-order.md` 為準：新增或修改開交易／上鎖的路徑，**同一個 Task** 以「表格列」寫進 §15（見「共用約定 · lock-order 表格」），不寫概括句；被本 Task 改得過時的既有段落（§15 清單第 5 列、例外 2 前提 a／d、「與其他路徑的關係」、§12（`:221`）與 §15 例外 1（`:338`）兩份 `user` 鎖清單）同一個 Task 改寫為現況。**「檢查結果」第 9 點（notification 多列互等）不得改寫為已解決**，只能補註「P6b 加預鎖後結構上消除，仍為推定（未以 GC21 測試證明）」。**本階段新增或改動到的 SQL（含被改寫的既有語句）一律寫成 `public."<表名>"`**（例如 `controllers/coupon.js:10` 的 `INSERT INTO public.coupon` 改為 `INSERT INTO public."coupon"`），計畫內的 SQL 片段也以此寫法為準，讓 `blocked_queries` 的斷言片段固定。
14. **列表一次查詢**：新增或改寫的列表一律用 P6a 計畫「共用約定」的列表 SQL 形狀（`WITH filtered … LEFT JOIN LATERAL … ORDER BY` 外層再排一次），排序帶主鍵 tie-break，`dbdata = { data, total }`。
15. 動到 schema 就同步 `docs/db-contract.md`（新增「V9」～「V12」各一節，格式比照既有 V7、V8 節）與 `tests/test_migrations.py`；`tour_base` 與其他 view 不改，`tests/db_contract.py` 不動。
16. 時間比較一律在 DB 用 `now()`；backend `TZ=UTC` 不動。
17. **既有測試的修改**：每一條必須修改的既有測試，在該 Task 的 commit 訊息與 Task 18 報告 §1「必須修改的既有測試」逐條列出（檔名:行號、舊內容、新內容、理由）。本計畫已知的清單見各 Task 的「GC17」行。
18. **測試數以實際執行為準**：passed 數只抄 `pytest`／`scripts/ci.sh` 輸出。
19. **審查**（`~/.claude/CLAUDE.md`）：Task 標「雙審」者 reviewer-opus＋reviewer-fable 平行、互不看結果，由主對話比對；標「單審」者只派 reviewer-opus（派審查員不帶 model 參數）。有「必須修正」就退回 implementer、修完再審。同一錯誤第二次出現先諮詢 advisor。
20. E2E 一律 `wait_until="domcontentloaded"`，不用 `wait_for_timeout`；等 API 用 `page.expect_response`；登入沿用各 e2e 檔的 `_login`（`add_init_script` 寫 token）。UI 建立的行程標題以 `p3-` 開頭、優惠券代碼以 `P4` 開頭、FAQ 分類與客服主旨以 `p6b-` 開頭，測試結束清除。
21. **併發測試的決定性寫法**：測試自己開 `psycopg.connect(**_db_params())`（非 autocommit）當 holder，**由 holder 扮演競爭的其中一方**，API 只送另一方、在 `ThreadPoolExecutor` 背景執行，以 `tests/conftest.py::wait_until_blocked_by` 確認請求卡在 holder 的鎖上，**再以 `blocked_queries(db, holder_pid)` 斷言卡住的是預期的語句**（`pg_stat_activity.query` 含指定表名並以 `FOR UPDATE`／`FOR KEY SHARE` 結尾，或是指定的 `INSERT`），然後 commit／rollback holder，最後斷言回應。只需「不 500、結果一致」的情境用 `threading.Barrier` 多輪。不用固定秒數等待。
22. **同一時間只能跑一個 pytest**（`scripts/ci.sh` 也會跑 pytest，同樣適用）：每次執行 `uv run pytest` 或 `scripts/ci.sh` 前先 `until ! pgrep -f "[p]ytest" >/dev/null; do sleep 5; done`。
23. **突變驗證**：每個修 bug 的 Task 至少一次「改壞 → `docker compose up -d --build --wait backend`（前端改壞不需重建，Vite 熱更新）→ 目標測試變紅 → 還原 → 再綠」，輸出存 `docs/reports/evidence/phase-6b/task-N-mutation.txt`（列出改了哪一行、跑哪支測試、紅燈摘要）。
24. **migration**：一個 Task 至多一支，版號依序 V9、V10、V11、V12（見共用約定）；**已套用的 migration 不可修改**，要修正就加新版號。預檢（開頭以 `DO $$ … RAISE EXCEPTION` 中止）只適用於對既有資料加約束的 V9、V10；V11、V12 是新表，沒有預檢。
25. **錯誤不漏成 500**：新增或修改的端點，可預期的錯誤一律 4xx：23503（FK）、23505（唯一）、22021（控制字元）不得回 500；交易內的錯誤路徑一律 ROLLBACK 後回應，`ROLLBACK` 包 `try/catch`（P6a B.2 #20 的有保護寫法）。
26. **文字規則**：多行欄位（異動內容、FAQ 答案、客服內容與回覆、優惠券說明）用 `MULTILINE_TEXT`；單行欄位（主旨、FAQ 問題與分類、所有 keyword／country／region、優惠券代碼）用 `NO_CONTROL_CHARS`；兩者都在 `utils/Validator/paging_Validator.js`。前端顯示這些欄位一律文字插值，多行用 `white-space: pre-line`；**本階段新增或改寫的 `.vue` 不得出現 `v-html`**（每個前端 Task 的綠燈步驟跑 `grep -n "v-html" <本 Task 的 .vue>` 必須 0 筆）。
27. **會員端不變**（spec §1.3）：`tour_base` 的輸出欄位與語意不變；`tests/test_seed.py`、`test_views_*`、會員端既有測試全部維持綠。

### 共用約定（多個 Task 引用，值不得更改）

| 名稱 | 值 |
|---|---|
| migration | `backend/migrations/V9__p6b_notification_constraints.sql`（約束 `notification_type_check`、`notification_tour_id_type_key`）；`V10__p6b_coupon_code_unique.sql`（`coupon_code_key`）；`V11__p6b_faq.sql`（表 `faq`、trigger `trigger_set_updated_at_faq`）；`V12__p6b_service_ticket.sql`（表 `service_ticket`、`service_ticket_status_check`、`service_ticket_mail_status_check`） |
| 預檢訊息 | V9：`RAISE EXCEPTION 'V9：notification 有重複的 (tour_id, type) 或不在清單內的 type：%（P6b spec §3.1）'`；V10：`RAISE EXCEPTION 'V10：coupon.code 有重複：%（P6b spec §4.1）'`，不合格式的代碼 `RAISE NOTICE 'V10：coupon.code 不符 6 碼大寫英數：%'`（只列出、不中止） |
| 文字規則 | `MULTILINE_TEXT = /^[^\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]*$/`（允許 `\t`、`\n`、`\r`）；`NO_CONTROL_CHARS` 沿用 |
| 促銷價 | 在 SQL 計算：`round(t.price * (100 - $pct) / 100.0)`（numeric，.5 進位遠離零）；`notification.discount = discount_percent`；輸出 `discount_percent = n.discount::int` |
| 促銷期間 | `start_date`、`end_date` 用 `utils/dateRules.js::strictDate`（`YYYY-MM-DD`）；寫入 `start_date = $s::date`（00:00:00）、`end_date = $e::date + time '23:59:59'`（與 seed 一致） |
| notification 寫入鎖 | 交易內第一句：`SELECT tour_id FROM public."tour" WHERE tour_id = ANY($1::uuid[]) ORDER BY tour_id FOR KEY SHARE`（`$1` 為去重後的 id）；鎖到的列數少於 id 數 → `ROLLBACK`、404。之後只動 `type = <本路徑的 type>` 的列，依 `tour_id` 遞增逐筆寫入；改／刪先 `SELECT notification_id FROM public."notification" WHERE tour_id = ANY($1) AND type = $2 ORDER BY tour_id FOR UPDATE` |
| 優惠券改金額鎖 | `SELECT discount FROM public."coupon" WHERE coupon_id = $1 FOR UPDATE`（查無 404）→ 只在請求有 `discount_amount` **且與現值不同**時：`SELECT user_coupon_id, status FROM public."user_coupon" WHERE coupon_id = $1 ORDER BY user_coupon_id FOR UPDATE`，任一 `status IN (-1, 1)` → 409 → UPDATE 只含有送的欄位 |
| 客服單鎖 | 回覆與重寄：`SELECT … FROM public."service_ticket" WHERE ticket_id = $1 FOR UPDATE`；會員送出：`SELECT user_id FROM public."user" WHERE user_id = $1 FOR NO KEY UPDATE` 後計數再 INSERT |
| 待回覆上限 | 會員已有 **5** 筆 `status = 0` 時，第 6 筆 → 429 |
| 前端路由 | `/admin/manage/promotions`（`adminPromotions`，`meta.permission: 'promotion:read'`）、`change-info`（`adminChangeInfo`，`changeinfo:read`）、`coupons`（`adminCoupons`，`coupon:read`）、`website`（`website`，改 `meta.permission: 'faq:write'`，移除 `meta.roles`）、`service`（`service`，改 `meta.permission: 'service:reply'`，移除 `meta.roles`）；前台 `HomeLayout` 子路由 `faq`（`faq`，`views/front/faqPage.vue`） |
| 選單（`utils/adminMenu.js::ADMIN_MENU` 順序） | `dashboard`、`products`、`changeinfo`（`異動通知`）、`promotions`（`促銷管理`）、`coupons`（`優惠券管理`）、`orders`、`members`、`service`（`客服回覆`）、`website`（`網站管理`）；testid `admin-menu-<key>` |
| 前端 testid | `admin-promotion-row`、`admin-promo-tour-option`、`admin-changeinfo-row`、`admin-coupon-row`、`admin-faq-row`、`faq-category`、`faq-item`、`admin-ticket-row`、`admin-ticket-detail`、`ticket-mail-status`、`contact-form` |
| 會員中心分頁 | `TAB_KEYS` 加 `contact: '聯絡客服'`（`?tab=contact`），放在最後 |
| 測試資料前綴與清理 | 行程 `p3-`、券 `P4`、會員 `p0-`；FAQ `category` 與客服 `subject` 用 `p6b-`。`purge_leftover_test_data` 加刪 `faq WHERE starts_with(category, 'p6b-')`，回傳 dict 加 `"faqs"`。Task 12 新增 fixture `make_faq(db)`：`_make(category: str | None = None, question: str = 'p6b-問題', answer: str = '答案', sort_order: int = 1, is_published: bool = True) -> dict`（`category` 預設 `p6b-<uuid8>`，必須以 `p6b-` 開頭；teardown 刪除；`e2e/conftest.py` 匯出）。API 或 UI 建的 FAQ 在測試 `finally` 以 `DELETE FROM faq WHERE category = <該分類>` 清除；API 或 UI 建的 `P4` 券以 `conftest.delete_coupon` 清除；客服單隨 `delete_user` 清除 |
| evidence | `docs/reports/evidence/phase-6b/` |

### 共用約定 · 訊息（逐字）

| 範圍 | 訊息 |
|---|---|
| 共通 | 行程 id：`請選擇至少一個行程`（缺、空陣列）、`「行程」編號格式不正確`；keyword／country／region 控制字元：`「關鍵字」含有不允許的字元`、`「國家」含有不允許的字元`、`「地區」含有不允許的字元`（沿用 P6a） |
| 促銷 | `「折扣百分比」必須是 1 到 99 的整數`；日期 `strictDate('開始日期')`、`strictDate('結束日期')`；`「結束日期」不可早於「開始日期」`；查無 404 `查無旅遊項目：<缺少的 id，逗號分隔>`（沿用）；成功 200 `新增/修改成功`（沿用）；刪除 200 `刪除成功`／沒有任何促銷列時 200 `刪除失敗`（沿用） |
| 異動 | `請填寫「異動內容」`、`「異動內容」最長 1000 字`、`「異動內容」含有不允許的字元`、`「是否有異動」只能是 true 或 false`、`「上下架狀態」只能是 1 或 2`；POST 已有異動 409 `已存在異動通知`；查無 404 `查無此項目`（沿用）；成功 POST 200 `新增成功`、PATCH 200 `更新成功`、DELETE 200 `刪除成功`（沿用） |
| 優惠券 | `「優惠券代碼」必須是 6 碼大寫英數組合`、`請填寫「優惠券代碼」`、`「折抵金額」必須大於 0`、`請填寫「折抵金額」`、`「到期日」必須是合法日期`、`請填寫「到期日」`、`請填寫「優惠券說明」`、`「優惠券說明」最長 500 字`、`「優惠券說明」含有不允許的字元`、`請至少填寫一個欄位進行更新`（沿用）、`請選擇至少一張優惠券`（`coupon_ids` 缺或空）、`「優惠券」編號格式不正確`（`coupon_id` 缺或格式錯、`coupon_ids` 的元素格式錯）、`請選擇至少一位會員`（`user_ids` 缺或空）、`會員清單不可重複`（`user_ids` 有重複）、`「會員」編號格式不正確`（`user_id` 缺或格式錯、`user_ids` 的元素格式錯）；代碼重複 409 `優惠券代碼重複`；改金額被擋 409 `此優惠券已有會員套用或使用，不能修改折抵金額；請先取消使用此券的未付款訂單`；刪除被擋 409 `優惠券已綁定會員，不能刪除；若要停止使用，請改用「改期限」讓它失效`；指派競爭 409 `部分會員已綁定此優惠券`；查無 404 `查無此優惠卷`（沿用） |
| FAQ | `請填寫「分類」`、`「分類」最長 50 字`、`「分類」含有不允許的字元`；`請填寫「問題」`、`「問題」最長 200 字`、`「問題」含有不允許的字元`；`請填寫「答案」`、`「答案」最長 2000 字`、`「答案」含有不允許的字元`；`「是否發佈」必須是 true 或 false`；`「常見問題」編號格式不正確`；`請提供要排序的常見問題`；排序不符 409 `排序清單與目前資料不符，請重新整理`；查無 404 `查無此常見問題`；成功 `查詢成功`、201 `新增成功`、`更新成功`、`刪除成功`、`排序已更新` |
| 客服 | `請填寫「主旨」`、`「主旨」最長 100 字`、`「主旨」含有不允許的字元`；`請填寫「問題內容」`、`「問題內容」最長 2000 字`、`「問題內容」含有不允許的字元`；`請填寫「回覆內容」`、`「回覆內容」最長 2000 字`、`「回覆內容」含有不允許的字元`；`「狀態」只能是 0 或 1`；`「客服單」編號格式不正確`；送出 201 `已送出，客服會以 Email 回覆您`；超量 429 `待回覆的問題已達 5 筆，請等客服回覆後再送出`；查無 404 `查無此客服單`；已回覆 409 `此問題已回覆`；不可重寄 409 `只有寄送失敗的回覆可以重寄`；成功 `回覆成功`、`重寄完成`；信件主旨 `TripEasy 客服回覆：<subject>` |

### 共用約定 · lock-order 表格

§15 的「`tour` 取鎖路徑清單」：第 5 列改寫、新增第 10–14 列（欄位沿用該表：`#`、路徑、語句（`file:line`）、鎖模式、在交易內？、取得 `tour` 之後還可能等什麼）：

| # | 路徑 | 鎖模式 | 取得 `tour` 之後還可能等什麼（實作後以實際行號填入「語句」欄） |
|---|---|---|---|
| 5（改寫） | 促銷 upsert `POST /admin/promotions/upsert`（`post_admin_promotion`） | 明確 `FOR KEY SHARE`，`ORDER BY tour_id`，一句鎖多列，交易的第一個鎖 | 依 `tour_id` 遞增逐筆 `INSERT … ON CONFLICT (tour_id, type) DO UPDATE`（只有 `type = '促銷'`）：可能等同一 `(tour_id, '促銷')` 未提交的 INSERT（唯一索引）或該列的 `FOR UPDATE`（第 11 列）；不請求其他表 |
| 10 | 異動 POST（`post_Changeinfo`） | 同第 5 列 | 依 `tour_id` 遞增逐筆 INSERT `type = '異動'`：只可能等同一 `(tour_id, '異動')` 未提交的 INSERT；23505 → 409 |
| 11 | 促銷 DELETE（`delete_admin_promotion`） | 同第 5 列 | `notification` `type = '促銷'` 列 `FOR UPDATE`，`ORDER BY tour_id`；之後只 DELETE 同批列 |
| 12 | 異動 PATCH（`patch_Changeinfo`） | 同第 5 列 | `notification` `type = '異動'` 列 `FOR UPDATE`，`ORDER BY tour_id`；之後只 UPDATE 同批列 |
| 13 | 異動 DELETE（`delete_Changeinfo`） | 同第 5 列 | 同第 12 列，之後只 DELETE |

另在 §15 末尾新增「P6b 非 `tour` 鎖路徑」表（欄位：`#`、路徑、語句（`file:line`）、鎖模式、在交易內？、取得之後還可能等什麼、為什麼不成環），各 Task 寫自己的列：N1 優惠券 PATCH（Task 6）、N2 優惠券 DELETE（Task 6）、N3 優惠券 POST 與指派的 INSERT（隱含 KEY SHARE，Task 6）、N4 FAQ 重排（Task 12）、N5 客服送出（Task 14）、N6 客服回覆（Task 16）、N7 客服重寄（Task 16）、N8 優惠券批次改期限（Task 6）。另 §12（`:221`）與 §15 例外 1（`:338`）的 `user` 鎖清單在 Task 14、16 補上：客服送出的 `FOR NO KEY UPDATE`、`service_ticket` INSERT 的 `user_id` FK 對會員列取 KEY SHARE、回覆 UPDATE `replied_by` 的 FK 對工作人員列取 KEY SHARE。

### 權限矩陣（`tests/test_permission_matrix.py`）

新增權限 `faq:write`（admin、support）。`ENDPOINTS` 新增列（`passed` 以實測為準，不得是 500；下列為預期值，實測不同時 ⛔ 回報）：

| id | 方法 路徑（`/api/v1/admin` 之後） | 權限 | 探測 | 預期 passed | Task |
|---|---|---|---|---|---|
| `promotions.tours` | GET `/promotions/tours` | `promotion:read` | `params=PAGING` | 200 | 2 |
| `faq.list` | GET `/faq` | `faq:write` | — | 200 | 12 |
| `faq.post` | POST `/faq` | `faq:write` | `json={}` | 400 | 12 |
| `faq.order` | PATCH `/faq/order` | `faq:write` | `json={}` | 400 | 12 |
| `faq.patch` | PATCH `/faq/{uuid}` | `faq:write` | `json={}` | 400 | 12 |
| `faq.delete` | DELETE `/faq/{uuid}` | `faq:write` | — | 404 | 12 |
| `service.list` | GET `/service/tickets` | `service:reply` | — | 200 | 15 |
| `service.detail` | GET `/service/tickets/{uuid}` | `service:reply` | — | 404 | 15 |
| `service.reply` | POST `/service/tickets/{uuid}/reply` | `service:reply` | `json={}` | 400 | 16 |
| `service.resend` | POST `/service/tickets/{uuid}/resend` | `service:reply` | — | 404 | 16 |

漂移：`coupons.get`（`passed` 400 → 200，Task 5）；其餘既有列的狀態碼預期不變，訊息改變者在同一 Task 更新行尾註解。`test_matrix_covers_every_admin_route` 的 `mounts` 加 `['/faq', './src/routes/faq_admin']`（Task 12）、`['/service', './src/routes/service_admin']`（Task 15）。`FINGERPRINT_TABLES` 加 `faq`（Task 12）、`service_ticket`（Task 14）。合計 41 支。

## Review Focus

1. **編輯已被套用的券時，表單把沒改的金額一起送出**：管理者只改說明，預期 200，不是 409。→ Task 6 `test_patch_same_amount_on_applied_coupon_ok`；Task 9 E2E `test_edit_applied_coupon_description_ok`。
2. **兩個管理者同時按「重寄」**：只寄一封，一個 200、一個 409。→ Task 16 `test_concurrent_resend_sends_once`。
3. **折扣算出 .5 元**：促銷價依「共用約定 · 促銷價」進位，不因 JS／PG 取整差異而不同。→ Task 2 `test_upsert_promo_price_rounds_half_up`（price 150、1% → 149）。
4. **已過付款期限、但付款仍在進行中的訂單**：列在「待付款」，不列在「已逾時」（與列表 `is_overdue` 一致）。→ Task 11 `test_admin_orders_in_progress_past_deadline_stays_pending`。
5. **FAQ 重排送來不完整、重複或跨分類的 id**：409，該分類的排序完全不變。→ Task 12 `test_reorder_rejects_mismatched_ids`。

---

## 檔案結構

| 檔案 | 責任 | Task |
|---|---|---|
| `refs.env`、`docs/reports/evidence/phase-6b/task-0-verify.txt` | 分支、查證 | 0 |
| `backend/migrations/V9__p6b_notification_constraints.sql`、`tests/test_migrations.py`、`tests/test_views_a.py`、`tests/test_views_c.py` | notification 約束 | 1 |
| `backend/src/controllers/promotion.js`、`middlewares/promotion/index.js`、`utils/Validator/promotion_Validator.js`、`routes/promotions.js`、`tests/test_admin_promotions.py`（新） | 促銷 API | 2 |
| `backend/src/utils/Validator/paging_Validator.js`（`MULTILINE_TEXT`）、`controllers/admin.js`、`middlewares/admin/index.js`、`utils/Validator/admin_Validator.js`、`tests/test_admin_changeinfo.py`（新） | 異動通知 API | 3 |
| `tests/test_product_delete.py` | 刪商品 23503 防禦分支 | 4 |
| `backend/migrations/V10__p6b_coupon_code_unique.sql`、`controllers/coupon.js`、`middlewares/coupon/index.js`、`utils/Validator/coupon_Validator.js`、`tests/test_admin_coupons.py`（新）、`tests/conftest.py`（`make_coupon`） | 優惠券 | 5、6 |
| `frontend/src/views/admin/manage/promotionsPage.vue`、`changeInfoPage.vue`、`couponsPage.vue`（新）、`router/index.js`、`utils/adminMenu.js`、`utils/api.js`；`e2e/test_admin_promotions.py`、`test_admin_changeinfo.py`、`test_admin_coupons.py`（新） | 三個後台頁 | 7、8、9 |
| `frontend/src/utils/api.js`（403 interceptor）、`e2e/test_admin_access.py` | 403 重取權限 | 10 |
| `backend/src/utils/Validator/adminOrders_Validator.js`、`controllers/admin.js`（`get_adminOrders`）、`frontend/src/views/admin/manage/ordersPage.vue`、`tests/test_admin_orders.py`、`e2e/test_admin_orders.py` | 逾時篩選 | 11 |
| `backend/migrations/V11__p6b_faq.sql`、`utils/permissions.js`、`routes/faq.js`、`routes/faq_admin.js`、`controllers/faq.js`、`middlewares/faq/index.js`、`utils/Validator/faq_Validator.js`（新）、`server.js`、`tests/permission_table.py`、`tests/test_faq.py`（新） | FAQ API | 12 |
| `frontend/src/views/admin/manage/websiteSetting.vue`、`views/front/faqPage.vue`（新）、`components/FooterComponent.vue`、`e2e/test_admin_faq.py`（新） | FAQ 頁 | 13 |
| `backend/migrations/V12__p6b_service_ticket.sql`、`routes/service.js`、`routes/service_admin.js`、`controllers/service.js`、`middlewares/service/index.js`、`utils/Validator/service_Validator.js`、`utils/serviceTicket.js`、`utils/html.js`（新）、`tests/test_service.py`（新）、`tests/conftest.py`（`delete_user`、Mailpit helper）、`tests/dbfactory.py` | 客服 API | 14、15、16 |
| `frontend/src/views/admin/manage/serviceSetting.vue`、`views/admin/userprofilePage.vue`、`e2e/test_service_flow.py`（新） | 客服頁 | 17 |
| `docs/reports/phase-6b.md`（新）、`docs/lock-order.md`、`docs/db-contract.md`、`README.md` | 報告與文件 | 各 Task、18、20 |

---

### Task 0: 開分支、refs.env、讀碼推定查證（雙審：動 CI 設定）

**Files:**
- Modify: `refs.env`
- Create: `docs/reports/evidence/phase-6b/task-0-verify.txt`

每一項寫「指令、實際輸出、與預期是否相符」。**任何一項不符，⛔ 停下回報，不得自行調整後續 Task。**

- [ ] **Step 1: 開分支**：`git switch -c phase-6b main`；`git -C backend switch -c phase-6b main`；`git -C frontend switch -c phase-6b dev`；`refs.env` 改 `BACKEND_REF=phase-6b`、`FRONTEND_REF=phase-6b`。
- [ ] **Step 2: 查證**（每項附指令與輸出）：
  (a) `ls backend/migrations` 最大 versioned 是 `V8`；`flyway_schema_history` 有 1–8。
  (b) `SELECT tour_id, type, count(*) FROM notification GROUP BY 1,2 HAVING count(*) > 1` 0 列；`SELECT DISTINCT type FROM notification` 只有 `促銷`、`異動`。
  (c) `SELECT code, count(*) FROM coupon GROUP BY 1 HAVING count(*) > 1` 0 列；`SELECT code FROM coupon WHERE code !~ '^[A-Z0-9]{6}$'` 0 列。
  (d) seed 促銷：`SELECT count(*) FROM notification n JOIN tour t USING (tour_id) WHERE n.type = '促銷' AND n.promo_price <> round(t.price * (100 - n.discount) / 100.0)` 為 0（起草時 7 筆皆整除）。
  (e) `git -C backend grep -nEi '(INSERT INTO|UPDATE|DELETE FROM)\s+(public\.)?"?notification"?\b' -- src` 只命中 `controllers/admin.js`（3 句）、`controllers/promotion.js`（3 句）、`controllers/product.js`（刪除 1 句）。
  (f) `grep -rn "v-html" frontend/src` 的完整清單（預期含 `views/admin/manage/serviceSetting.vue`）。
  (g) **寄信失敗的觸發手法探測**（不停 Mailpit、不改 `.env`，探測的是 Task 16 走真正 API 時會用的手法）：以 `make_user` 同樣的 INSERT 手法建一位 `p0-` 會員後，用 `docker compose exec -T backend node -e "require('./src/utils/mailer').send({to:'',subject:'x',html:'x'}).then(()=>console.log('SENT'),e=>console.log('FAILED '+e.code+' '+e.message))"` 確認空收件者會被 nodemailer 拒絕（預期 `FAILED EENVELOPE No recipients defined`，數秒內結束）、Mailpit 沒有新信；並確認 `UPDATE "user" SET email = '' WHERE user_id = <該會員>` 不違反任何約束（`user_email_lower_key` 只要同時間沒有第二個空 email 即可）。探測完刪除該會員。另探測「SMTP 回 250 之後立刻查得到」：寄一封給 `p6b-probe2@example.com`，`node` 結束後立即（不輪詢）查 `GET /api/v1/search?query=to:p6b-probe2@example.com`，連做 5 次記錄是否已有 1 封；若有任何一次查不到，Task 16 的「恰好一封」斷言改為「`wait_for_mail(address, 2, timeout=5)` 逾時後長度仍為 1」。空收件者手法不可行時不停下，evidence 記「不可行」，Task 16 的失敗路徑列為已知缺口（**不得改用 `node -e` 直接呼叫內部函式來冒充 API 覆蓋**）。
  (h) `docs/lock-order.md` 頂端核對基準是 `1dfe631`，HEAD `fcf2ef5`；`git -C backend diff --stat 1dfe631 fcf2ef5` 記錄（P6a final fix 只動 validator，`controllers/` 的行號不變）。
  (i) 測試收集數基準：`uv run pytest --collect-only -q tests | tail -1`、`… e2e | tail -1`（P6a 結束為 1463＋204）。
- [ ] **Step 3: Commit**（總覽）：`git add refs.env docs/reports/evidence/phase-6b/task-0-verify.txt`；`chore: refs.env 指向 phase-6b、P6b 讀碼推定查證`。

## 第一批：促銷與異動通知

### Task 1: V9 notification 的 type CHECK 與 (tour_id, type) 唯一（雙審：共用 schema、改既有測試）

**Files:**
- Create: `backend/migrations/V9__p6b_notification_constraints.sql`
- Modify: `tests/test_migrations.py:1,16`、`tests/test_views_a.py:248-262`、`tests/test_views_c.py:70-76,146-147`、`docs/db-contract.md`（新增「V9（P6b Task 1）」節；`tour_base` 節的「同類取最新」註記改為「V9 之後不會出現同類多筆」）

**Interfaces:**
- Produces（V9）：預檢（共用約定 · 預檢訊息，列出違規的 `tour_id:type`）→ `ALTER TABLE notification ADD CONSTRAINT notification_type_check CHECK (type IN ('促銷','異動'))` → `ADD CONSTRAINT notification_tour_id_type_key UNIQUE (tour_id, type)`。
- GC17：`test_views_a.py:248-262` `test_tour_base_latest_notification_of_same_type_wins` **刪除**（約束後同類多筆不可能；「各類各取一列」已由同檔 `test_tour_base_promo_and_change_in_one_row` 覆蓋，實作者確認該測試斷言了 `異動通知內容`，沒有就在該測試補一行斷言）；`test_views_c.py:70-76` 改名 `test_favorite_one_row_per_favorite_with_both_notification_types`，迴圈改為一筆促銷＋一筆異動；`:146-147` 同樣改為一筆促銷＋一筆異動（`hotel` 的兩輪迴圈保留）。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_migrations.py`）
  - `test_flyway_applied_v1_to_v8` 改名 `test_flyway_applied_v1_to_v9`（集合 ⊇ `{"1",…,"9"}`）；模組 docstring 改 V1–V9。
  - `test_notification_type_check(tx)`：`insert(tx, "notification", type="其他")` → `psycopg.errors.CheckViolation`。
  - `test_notification_unique_tour_type(tx)`：同一行程第二筆 `促銷` → `UniqueViolation`；同一行程 `促銷`＋`異動` 各一 → 成功。
  - `test_v9_precheck_aborts_on_duplicate(tx)`：tx 內 `ALTER TABLE notification DROP CONSTRAINT notification_tour_id_type_key`、`DROP CONSTRAINT notification_type_check`，插入同一行程兩筆 `促銷`，執行 V9 檔案全文 → `psycopg.errors.RaiseException`，訊息以 `V9：` 開頭並含該 `tour_id`。
  - `test_v9_precheck_aborts_on_unknown_type(tx)`：同上手法，插入 `type='其他'` → `RaiseException`。
  - 依 Interfaces 改寫三處既有測試。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_migrations.py tests/test_views_a.py tests/test_views_c.py -v --tb=short`。預期紅：`test_flyway_applied_v1_to_v9`、兩支約束測試、兩支預檢測試（V9 檔不存在）；改寫後的兩支 `test_views_c` 測試為回歸測試（預期綠）。存 `task-1-red.txt`，commit 總覽 `test: notification 的 type 限定與同類唯一 🔴`。
- [ ] **Step 3: 實作**：V9；`docker compose run --rm flyway`。
- [ ] **Step 4: 綠燈**：`uv run pytest tests -q`（全綠，含 `test_seed.py` 的 notification 計數 9）。突變（預檢測試直接讀檔執行，不需重跑 flyway）：暫時把 V9 預檢的 type 清單條件拿掉 → `test_v9_precheck_aborts_on_unknown_type` 紅 → **還原檔案**（`git -C backend diff --exit-code migrations/` 無差異，否則 Flyway checksum 會不符）；存 `task-1-mutation.txt`。commit backend `feat: V9 notification 限定促銷／異動且同行程同類唯一 🟢`；總覽 `docs: 契約記錄 V9`。

### Task 2: 促銷 API：只動促銷列、交易與鎖、折扣百分比、行程挑選列表（雙審）

**Files:**
- Create: `tests/test_admin_promotions.py`
- Modify: `backend/src/controllers/promotion.js`（全部三支＋新增 `get_admin_promotionTours`）、`middlewares/promotion/index.js`（全檔改 `userMessage`，新增 `getPromotionTours`；移除 `postPromotions`／`deletetPromotions` 內不加鎖的行程查詢，改由 controller 交易內處理）、`utils/Validator/promotion_Validator.js`、`routes/promotions.js`（`router.get('/tours', …)` 宣告在 `router.get('/')` 之後即可）、`tests/test_permission_matrix.py`（`promotions.tours` 列；`promotions.upsert`／`.delete` 行尾註解）、`tests/test_validator_sweep.py`、`docs/lock-order.md`（§15 清單第 5 列改寫、第 11 列；例外 2 前提 a、d；「與其他路徑的關係」中促銷 INSERT 回 500 的句子；前提 d 與「檢查結果」第 9 點的補註留到 Task 3）

**Interfaces:**
- Produces（validator，`promotion_Validator.js`）：`createPromotionSchema`：`tour_ids`（單一 UUID 或 1–50 個 UUID 的陣列）、`discount_percent`（整數 1–99）、`start_date`、`end_date`（`strictDate`，`end_date >= start_date`）；未知欄位（含舊的 `discount_rate`）→ 400（Joi 預設，訊息走 `userMessage` 的通用訊息）。`deletePromotionSchema`：`tour_ids`。`queryPromotionSchema`：`pagingSchema.keys({ keyword, country, region, create_date })`，`keyword` 比照 `admin_Validator.js::userinfoSchema` 的 keyword 規則，`country`／`region` 加 `NO_CONTROL_CHARS`，`create_date` 用 `strictDate('建立日期').optional()`（`strictDate` 預設必填）。`promotionToursSchema`：`pagingSchema.keys({ keyword })`。
- Produces（API）：
  - `GET /admin/promotions`：列表 SQL 形狀，`filtered` = `public."tour_base" tb JOIN public."notification" n ON n.tour_id = tb."旅遊編號" AND n.type = '促銷'` 加原有篩選（`create_date` 以 `(tb."建立時間" AT TIME ZONE 'Asia/Taipei')::date = $n::date`），排序 `tb."更新時間" DESC, tb."旅遊編號"`；每筆保留原有欄位（偏好分類轉換照舊）並加 `discount_percent`；`dbdata = { data, total }`。
  - `GET /admin/promotions/tours`（`promotion:read`）：列表 SQL 形狀，`filtered` = `public."tour" t LEFT JOIN public."notification" n ON n.tour_id = t.tour_id AND n.type = '促銷'`，`keyword` 比對 `t.title ILIKE '%'||$k||'%' ESCAPE '\'`（`escapeLike`），排序 `t.created_at DESC, t.tour_id`；每筆 `{ tour_id, title, status, price, promotion: { start_date, end_date, discount_percent, promo_price } | null }`（含下架）。
  - `POST /admin/promotions/upsert`：交易；「notification 寫入鎖」；依 `tour_id` 遞增逐筆 `INSERT INTO public."notification" (tour_id, type, discount, start_date, end_date, promo_price) SELECT $tour, '促銷', $pct, $s::date, $e::date + time '23:59:59', round(t.price * (100 - $pct) / 100.0) FROM public."tour" t WHERE t.tour_id = $tour ON CONFLICT (tour_id, type) DO UPDATE SET discount = EXCLUDED.discount, start_date = EXCLUDED.start_date, end_date = EXCLUDED.end_date, promo_price = EXCLUDED.promo_price`；COMMIT；200 `新增/修改成功`。
  - `DELETE /admin/promotions`：交易；「notification 寫入鎖」（行程不存在 → 404 `查無旅遊項目：…`，沿用現有契約）→ 鎖住 `type = '促銷'` 的列 → DELETE；刪到 0 列回 200 `刪除失敗`、否則 `刪除成功`（沿用）。
  - `ENDPOINTS` 加 `promotions.tours`。sweep：`promotion.create`、`promotion.delete`、`promotion.query`、`promotion.tours` targets；scan parametrize 加 `promotion`（全檔）。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_admin_promotions.py`；寫入一律 `make_user(role="marketing")`，行程 `make_tour`）
  - `test_upsert_creates_promotion_with_percent`：price 45000、`discount_percent=10`、`2026-12-01`～`2026-12-31` → 200 `新增/修改成功`；DB 該行程恰一筆促銷：`discount == 10`、`promo_price == 40500`、`start_date == 2026-12-01 00:00:00`、`end_date == 2026-12-31 23:59:59`。
  - **Review Focus 3** `test_upsert_promo_price_rounds_half_up`：price 150、`discount_percent=1` → `promo_price == 149`。
  - `test_upsert_keeps_change_notice`：DB 先建同一行程的 `異動`（`change_desc="班機異動"`）與 `促銷` → upsert → `異動` 那列的 `notification_id`、`change_desc`、`updated_at` 都不變；`促銷` 仍是同一個 `notification_id`、值已更新；`tour_base` 的 `異動通知內容 == "班機異動"`。
  - `test_upsert_batch_404_inserts_nothing`：一個存在、一個隨機 uuid → 404 `查無旅遊項目：<隨機 uuid>`；存在的行程沒有新的促銷列。
  - `test_upsert_waits_for_tour_delete_then_404`（P6a B.2 #1）：holder `SELECT … FROM tour WHERE tour_id = %s FOR UPDATE` 後刪子資料與 `tour` 不提交 → 背景 upsert → `wait_until_blocked_by` → `blocked_queries` 含 `FROM public."tour"` 且以 `FOR KEY SHARE` 結尾 → holder commit → 404（不是 500）。
  - `test_upsert_validation`（parametrize `discount_percent` 為 0、100、10.5、`"x"` → 400 `「折扣百分比」必須是 1 到 99 的整數`；`end_date` 早於 `start_date` → 400 `「結束日期」不可早於「開始日期」`；只送舊欄位 `discount_rate: 0.9` → 400）。
  - `test_concurrent_upserts_same_tour_no_500`：`Barrier(2)` 8 輪、兩個 upsert 同一行程 → 都 200、該行程恰一筆促銷。
  - `test_delete_only_removes_promotion`：行程同時有促銷與異動 → DELETE → 促銷 0 筆、異動那列不變、`tour_base."異動通知內容"` 不變。
  - `test_delete_unknown_tour_is_404`（回歸測試）。
  - `test_list_has_discount_percent_and_total`：兩個標題含專屬關鍵字的行程各有促銷 → `keyword` 隔離 → `total == 2`、每筆 `discount_percent` 等於設定值、`通知狀態 == "促銷"`。
  - `test_list_control_chars_is_400`（parametrize `keyword`／`country`／`region` × `%00`、`a%00b`、`%7f`，原始 query string，訊息見共用約定）。
  - `test_tours_lists_offshelf_and_promotion_state`：`make_tour(status=2)` 與上架行程各一（標題含關鍵字），其一有促銷 → 兩個都在、下架的 `status == 2`、有促銷的 `promotion.discount_percent` 正確、另一個 `promotion is None`。
  - `test_tours_keyword_percent_is_literal`、`test_tours_page_past_end_keeps_total`。
  - 矩陣與 sweep 依 Interfaces。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_promotions.py tests/test_permission_matrix.py tests/test_validator_sweep.py -v --tb=short`。預期紅：`discount_percent` 不被接受（舊 validator 要 `discount_rate`）、upsert 覆蓋異動列、刪除連異動一起刪、`/tours` 不存在、列表沒有 `discount_percent`／`total`、控制字元回 500、holder 測試回 500 或不等鎖、sweep 新 target 洩漏參數名；`test_delete_unknown_tour_is_404` 為回歸測試。存 `task-2-red.txt`，commit 總覽 `test: 促銷只動促銷列、折扣百分比、交易與鎖、行程挑選列表 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docs/lock-order.md` 依共用約定改寫第 5 列、加第 11 列（填實際行號），例外 2 前提 a、d 與「與其他路徑的關係」中促銷 INSERT 的描述改為現況。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest tests -q`。突變（各一次，GC23）：拿掉 `AND type = '促銷'`（刪除）→ `test_delete_only_removes_promotion` 紅；拿掉預鎖 → `test_upsert_waits_for_tour_delete_then_404` 紅；`promo_price` 改成在 JS 算 `price * (100 - pct) / 100` 不取整 → `test_upsert_promo_price_rounds_half_up` 紅。commit backend `fix: 促銷 API 只動促銷列、改用折扣百分比、交易內依行程編號預鎖，新增行程挑選列表 🟢`；總覽 `docs: 上鎖順序改寫促銷寫入`。

### Task 3: 異動通知 API：只動異動列、PATCH 驗證修正、多行文字規則（雙審）

**Files:**
- Create: `tests/test_admin_changeinfo.py`
- Modify: `backend/src/utils/Validator/paging_Validator.js`（匯出 `MULTILINE_TEXT`）、`utils/Validator/admin_Validator.js:105-131`（`postChangeinfo`、`getChangeinfo`、`patchChangeinfo`、`deleteChangeinfo` 改寫）、`middlewares/admin/index.js:143-308`（四支改為只驗證、`userMessage`、`req.query = value`）、`controllers/admin.js:134-261`（四支改寫）、`tests/test_permission_matrix.py`（`changeinfo.*` 行尾註解）、`tests/test_validator_sweep.py`、`docs/lock-order.md`（第 10、12、13 列；前提 d；「檢查結果」第 9 點）

**Interfaces:**
- Produces（`paging_Validator.js`）：`MULTILINE_TEXT`（共用約定），與 `NO_CONTROL_CHARS` 一起匯出。
- Produces（validator）：`postChangeinfo`／`patchChangeinfo`：`{ tour_ids: UUID[1..50], message: string trim、1–1000、MULTILINE_TEXT }`；`deleteChangeinfo`：`{ tour_ids }`；`getChangeinfo`：`pagingSchema.keys({ status: '1'|'2', keyword, country, region, has_change: Joi.boolean() })`，`stripUnknown: true` 保留（未知參數忽略，`create_date` 因此不再生效，見報告），middleware 把驗證後的值寫回 `req.query`。
- Produces（API）：
  - `GET /admin/change-info`：列表 SQL 形狀，`filtered` = `public."tour_base" tb` 加篩選；`has_change` → `EXISTS (SELECT 1 FROM public."notification" n WHERE n.tour_id = tb."旅遊編號" AND n.type = '異動') = $h`；排序 `tb."建立時間" DESC, tb."旅遊編號"`；欄位為既有 10 欄加 `"異動通知內容"`；`dbdata = { data, total }`。
  - `POST`：交易；「notification 寫入鎖」（404 `查無此項目`）→ 這批行程已有 `type = '異動'` → 409 `已存在異動通知` → 依 `tour_id` 遞增 INSERT；23505 → 409 同訊息。已有促銷不擋。
  - `PATCH`：交易；「notification 寫入鎖」→ 鎖 `type = '異動'` 列，筆數少於行程數 → 404 `查無此項目` → UPDATE `change_desc`。
  - `DELETE`：同 PATCH，最後 DELETE。
  - sweep：`admin.postChangeinfo`、`admin.getChangeinfo`、`admin.patchChangeinfo`、`admin.deleteChangeinfo` targets；scan 加 `admin.post_Changeinfo`、`admin.get_Changeinfo`、`admin.patch_Changeinfo`、`admin.delete_Changeinfo`。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_admin_changeinfo.py`；寫入一律 `make_user(role="product_manager")`）
  - `test_multiline_text_rule`：`docker compose exec -T backend node -e` 載入 `paging_Validator.js`，`MULTILINE_TEXT` 接受 `"a\tb\nc\r\n"`，拒絕 `\u0000`～`\u0008`、`\u000b`、`\u000c`、`\u000e`～`\u001f`、`\u007f` 每一個（以標記行輸出 JSON 後在 pytest 比對）。
  - `test_post_on_tour_with_promotion_ok`：行程已有促銷 → 200 `新增成功`，兩列都在、促銷列不變。
  - `test_post_duplicate_change_is_409`；`test_post_unknown_tour_is_404_nothing_inserted`（一個存在、一個不存在 → 404，存在的沒有新列）。
  - `test_post_waits_for_tour_delete_then_404`（P6a B.2 #1，寫法同 Task 2）。
  - `test_post_waits_for_same_change_insert_then_409`：holder 對該行程 `FOR KEY SHARE` 後 INSERT 一筆 `異動` 不提交 → 背景 POST → `blocked_queries` 含 `INSERT INTO public."notification"` → holder commit → 409 `已存在異動通知`、該行程恰一筆異動。
  - `test_patch_updates_change_desc`（原本必 400）：→ 200 `更新成功`、`change_desc` 為新值、同行程促銷列不變。
  - `test_patch_without_change_is_404`：行程只有促銷 → 404 `查無此項目`、促銷列不變。
  - `test_delete_only_removes_change`。
  - `test_message_multiline_kept`（`"第一行\n第二行\t"` → 200、DB 原樣）；`test_message_rejected`（parametrize `\u0000`、`\u0007`、`\u007f` → 400 `「異動內容」含有不允許的字元`；1001 字 → `「異動內容」最長 1000 字`；空白 → `請填寫「異動內容」`）。
  - `test_get_has_change_filter_and_content`：兩個標題含關鍵字的行程、其一有異動 → `has_change=true` 只回它且 `異動通知內容` 正確；`false` 只回另一個；`total` 各為 1。
  - `test_get_lists_offshelf_tours`；`test_get_control_chars_is_400`（`keyword`／`country`／`region`，同 Task 2）。
  - **互蓋回歸** `test_cross_type_isolation(api, db, make_user, make_tour, op)`（parametrize `promo_upsert`、`promo_delete`、`change_post`、`change_patch`、`change_delete`）：行程同時有促銷與異動（`change_post` 情境先只建促銷）→ 執行該操作 → **另一類**的 `notification` 列（`notification_id`、所有欄位、`updated_at`）與 `tour_base` 對應欄位（促銷：`促銷價錢`／`促銷開始日期`／`促銷結束日期`；異動：`異動通知內容`）前後相同。
  - 矩陣、sweep 依 Interfaces。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_changeinfo.py tests/test_permission_matrix.py tests/test_validator_sweep.py -v --tb=short`。預期紅：`MULTILINE_TEXT` 不存在、有促銷時 POST 回 400、PATCH 必 400、PATCH／DELETE 動到促銷列、多行內容被 `nonEmptyString` 以外的規則忽略或控制字元回 500、`has_change`／`異動通知內容`／`total` 不存在、holder 測試回 500；互蓋測試中 `promo_*` 兩個情境已在 Task 2 修好（回歸測試）。存 `task-3-red.txt`，commit 總覽 `test: 異動通知只動異動列、PATCH 可用、多行文字規則 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docs/lock-order.md` 加第 10、12、13 列，前提 d 改為現況（notification 的寫入者只剩第 5、10–13 列與刪除，皆在交易內先取 `tour` 鎖），「檢查結果」第 9 點**維持已知缺口**，只在該點末尾補註：「P6b：notification 的寫入路徑都先依 `tour_id` 取 `tour` 的 KEY SHARE，與刪除的 `FOR UPDATE` 互斥，且同 `(tour_id, type)` 至多一列，推論多列互等在結構上已消除；仍為推定，未以 GC21 測試證明」。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest tests -q`。突變：PATCH validator 的 key 改回 `tour_id` → `test_patch_updates_change_desc` 紅；拿掉 PATCH 的 `AND type = '異動'` → `test_cross_type_isolation[change_patch]` 紅。commit backend `fix: 異動通知只動異動列、PATCH 驗證修正、交易內依行程編號預鎖、多行文字規則 🟢`；總覽 `docs: 上鎖順序改寫異動通知寫入、notification 多列互等補註推論`。

### Task 4: 刪除商品的 23503 防禦分支補測試（單審；P6a B.2 #11）

**Files:**
- Modify: `tests/test_product_delete.py`、`tests/conftest.py`（`purge_leftover_test_data` 清臨時 FK 表）

**Interfaces:**
- Consumes：`controllers/product.js:1513-1517` 的防禦分支（23503 → 409 `DELETE_BLOCKED_MESSAGE`）；`tests/test_product_delete.py` 既有的 `_assert_no_open_tx`。

- [ ] **Step 1: 寫測試** `test_delete_fk_defense_branch_is_409(api, db, make_user, make_tour)`：以 autocommit 的 `db` 建立真實表 `p6b_tmp_fk_<uuid8>`（`tour_id uuid NOT NULL REFERENCES tour(tour_id)`），INSERT 一列指向 `make_tour(with_detail=False)`；`make_user(role="admin")` 送 `DELETE /admin/product` → 409、訊息為刪除被擋訊息、行程仍在、`_assert_no_open_tx([tour_id])`；`finally` 中 `DROP TABLE IF EXISTS`。另在 `tests/conftest.py::purge_leftover_test_data` 加：查 `pg_tables` 中 `tablename LIKE 'p6b\_tmp\_fk\_%'` 的表逐一 `DROP TABLE IF EXISTS`（前次中斷留下的臨時表），回傳 dict 加 `"tmp_fk_tables"`。
- [ ] **Step 2: 跑**：`uv run pytest tests/test_product_delete.py -v --tb=short`，預期綠（回歸測試，防禦分支既有）。
- [ ] **Step 3: 突變**：拿掉 `if (error.code === '23503')` 分支 → 該測試 500 變紅 → 還原 → 綠；存 `task-4-mutation.txt`。
- [ ] **Step 4: Commit**（總覽）：`test: 刪除商品的外鍵防禦分支（臨時 FK 表觸發）`，訊息註明「預期即綠，以突變驗證」。P6a B.2 #11 的「多列死鎖」：V9 加預鎖後結構上消除，仍為推定（未以 GC21 測試證明），報告照此註明。

## 第二批：優惠券

### Task 5: V10 代碼唯一、代碼格式、驗證訊息、列表分頁（雙審：migration＋共用 fixture）

**Files:**
- Create: `backend/migrations/V10__p6b_coupon_code_unique.sql`、`tests/test_admin_coupons.py`
- Modify: `backend/src/utils/Validator/coupon_Validator.js`（全部訊息、`coupon` pattern、`description` 規則、`queryCouponSchema` 加分頁）、`middlewares/coupon/index.js`（全檔 `userMessage`；`getCoupon` 寫回 `req.query`）、`middlewares/admin/index.js:311-399`（`get_userCoupon`、`delete_userCoupon` 改 `userMessage`）、`controllers/coupon.js:5-70`（`post_admin_coupon` 的 23505 → 409；`get_admin_coupon` 改列表 SQL 形狀）、`tests/conftest.py:510-531`（`make_coupon`）、`tests/test_migrations.py`、`tests/test_permission_matrix.py`（`coupons.get` 400 → 200；`members.unbind`、`coupons.*` 行尾註解）、`tests/test_validator_sweep.py`、`docs/db-contract.md`（V10 節）
- GC17：`tests/conftest.py::make_coupon` 改為遇 `psycopg.errors.UniqueViolation` 換一個代碼重試，最多 5 次（code 仍為 `P4` + 4 碼大寫十六進位）；`test_permission_matrix.py` 的 `coupons.get` 列 `passed=400 → 200`；`test_migrations.py` 的 `_v1_to_v9 → _v1_to_v10`。

**Interfaces:**
- Produces（V10）：預檢（重複 → EXCEPTION；格式不符 → NOTICE）→ `ALTER TABLE coupon ADD CONSTRAINT coupon_code_key UNIQUE (code)`。
- Produces（validator）：`coupon`：`Joi.string().pattern(/^[A-Z0-9]{6}$/)`；`discount_amount`：`number > 0`；`end_date`：`Joi.date().iso()`（沿用）；`description`：trim、1–500、`MULTILINE_TEXT`；`queryCouponSchema = pagingSchema.keys({ coupon })`（`coupon` 為精確比對，沿用）。訊息全部依共用約定。
- Produces（API）：`GET /admin/coupons`：列表 SQL 形狀，排序 `created_at DESC, coupon_id`，`dbdata = { data: [{ coupon_id, code, discount, description, expire_date, created_at }], total }`。`POST`：middleware 預檢重複維持；`controllers/coupon.js:10` 的 INSERT 改寫為 `INSERT INTO public."coupon" (code, discount, description, expire_date) VALUES …`（GC13，Task 5 holder 測試的斷言片段依此），遇 23505 → 409 `優惠券代碼重複`。

- [ ] **Step 1: 寫紅燈測試**
  - `tests/test_migrations.py`：`test_flyway_applied_v1_to_v10`；`test_coupon_code_unique(tx)`（同代碼第二筆 → `UniqueViolation`）；`test_v10_precheck_aborts_on_duplicate(tx)`（tx 內 drop `coupon_code_key`、插入兩筆同代碼、執行 V10 全文 → `RaiseException`，訊息以 `V10：` 開頭）；`test_v10_bad_format_only_notice(tx)`（drop 約束、插入 `abc`、`conn.add_notice_handler` 收集 → 執行 V10 不拋錯、NOTICE 含 `abc`）。
  - `tests/test_admin_coupons.py`（寫入一律 `make_user(role="marketing")`）：`test_post_ok`（`P4` 開頭 6 碼 → 201）；`test_post_rejects_bad_code_format`（parametrize `abc123`、`ABC12`、`ABC1234`、`AB-123` → 400 `「優惠券代碼」必須是 6 碼大寫英數組合`）；`test_post_duplicate_code_is_409`（回歸測試）；`test_post_waits_for_same_code_insert_then_409`（holder INSERT 同代碼不提交 → 背景 POST → `blocked_queries` 含 `INSERT INTO public."coupon"` → commit → 409 `優惠券代碼重複`、該代碼 1 筆）；`test_description_multiline_ok`；`test_description_control_char_is_400`；`test_list_paging_and_total`（`page=1&limit=2` → 200、`len(data) <= 2`、`total` 為整數；`coupon=<自建代碼>` → `total == 1`）；`test_list_page_past_end_keeps_total`；`test_user_coupons_bad_uuid_message`（`GET /admin/members/not-a-uuid/coupons` → 400、訊息 `「會員」編號格式不正確`）；`test_unbind_missing_coupon_id_message`（body `{}` → 400 `「優惠券」編號格式不正確`）。
  - `tests/test_admin_coupons.py::test_make_coupon_retries_on_code_collision(make_coupon, monkeypatch)`：先 `make_coupon()` 建一張（代碼 `P4` + `uuid.uuid4().hex[:4].upper()`）；再 `monkeypatch.setattr(conftest.uuid, "uuid4", <依序回傳兩個 UUID 物件的函式>)`——**只換 conftest 模組內的參照**，第一個 UUID 的 `hex[:4].upper()` 等於第一張的後 4 碼（碰撞比的是這 4 碼），第二個不同 → `make_coupon()` 成功、代碼等於 `P4` + 第二個的 `hex[:4].upper()`。
  - 矩陣、sweep：sweep 加 `coupon.create`、`coupon.update`、`coupon.query`、`coupon.expiry`、`coupon.delete`、`coupon.assign`、`coupon.userCoupon`、`coupon.deleteUserCoupon` targets；scan 加 `coupon`（全檔）、`admin.get_userCoupon`、`admin.delete_userCoupon`。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_coupons.py tests/test_migrations.py tests/test_permission_matrix.py tests/test_validator_sweep.py -v --tb=short`。預期紅：V10 相關、格式不擋、GET 帶 `page` 400、23505 回 500、訊息含 `「coupon_ids」` 等參數名、`make_coupon` 不重試。存 `task-5-red.txt`，commit 總覽 `test: 優惠券代碼唯一與格式、驗證訊息、列表分頁 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docker compose run --rm flyway`。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest tests -q`。突變：拿掉 `coupon` 的 `pattern` → `test_post_rejects_bad_code_format` 紅；拿掉 23505 轉換 → holder 測試紅；暫時拿掉 V10 預檢的重複檢查 → `test_v10_precheck_aborts_on_duplicate` 紅 → 還原檔案（同 Task 1，`git diff --exit-code` 確認）。commit backend `fix: 優惠券代碼唯一且限 6 碼大寫英數、驗證訊息不含參數名、列表分頁 🟢`；總覽 `test: make_coupon 遇代碼衝突重試`、`docs: 契約記錄 V10`。

### Task 6: 優惠券 PATCH／DELETE／指派：部分更新、已綁定券的金額規則、交易與鎖（雙審）

**Files:**
- Modify: `backend/src/controllers/coupon.js`（`patch_admin_couponDetails`、`patch_admin_couponExpiry`、`delete_admin_coupon`、`post_admin_assigncoupon`）、`utils/Validator/coupon_Validator.js`（`user_ids` 加 `.unique()`）、`middlewares/coupon/index.js`（`patch_DetailCoupon` 移除不排除自己的重複檢查；其餘存在檢查保留）、`tests/test_admin_coupons.py`、`tests/test_permission_matrix.py`（`test_denied_valid_request_changes_nothing` 加 `coupons.update` case：marketing 以外沒有 `coupon:write` 的角色改說明 → 403、說明不變）、`docs/lock-order.md`（N1、N2、N3、N8 列；§13 解除綁定與 §4 `reserveDiscount` 段落各加一句指向 N1 的表格列，不寫概括句）

**Interfaces:**
- Produces（`PATCH /admin/coupons/update/:coupon_id`）：交易；「優惠券改金額鎖」；只 UPDATE 有送的欄位（`coupon → code`、`discount_amount → discount`、`description`、`end_date → expire_date`）；`coupon` 與其他券重複（`code = $1 AND coupon_id <> $2`）→ 409 `優惠券代碼重複`，23505 同；200 `修改成功`（沿用）。
- Produces（`DELETE /admin/coupons`）：交易；`SELECT coupon_id FROM public."coupon" WHERE coupon_id = ANY($1) ORDER BY coupon_id FOR UPDATE`（筆數不足 → 404 `查無以下優惠卷: …`，沿用）→ `SELECT DISTINCT coupon_id FROM public."user_coupon" WHERE coupon_id = ANY($1)` 有任一 → 409（共用約定訊息），`dbdata = { blocked: [coupon_id…]（排序）}`，整批不刪 → DELETE；23503 → 409 同訊息。
- Produces（`PATCH /admin/coupons/expiry`）：交易；`SELECT coupon_id FROM public."coupon" WHERE coupon_id = ANY($1) ORDER BY coupon_id FOR UPDATE`（`$1` 去重；筆數不足 → 404 `查無以下優惠卷: …`，沿用）→ UPDATE `expire_date` → COMMIT；200 `修改成功`（沿用）。
- Produces（`POST /admin/coupons/assign`）：validator 的 `user_ids` 陣列加 `.unique()`（訊息 `會員清單不可重複`）；controller 把 `user_ids`（單一字串轉陣列）**排序後**以 `INSERT INTO public."user_coupon" (user_id, coupon_id, status) VALUES …` 依序 INSERT（改寫 `controllers/coupon.js:208-212` 的既有語句；GC13，Task 6 holder 測試的斷言片段依此），使多列 FK 檢查對 `user` 取 KEY SHARE 的順序固定；交易內 INSERT（**移除** `ON CONFLICT DO NOTHING`）；23505 → 409 `部分會員已綁定此優惠券`；23503（`user_coupon_coupon_id_fkey`）→ 404 `查無此優惠卷`；成功 201 `成功綁定 N 位使用者`（沿用）。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_admin_coupons.py`）
  - `test_patch_only_sent_fields`：只送 `description` → 200，`code`／`discount`／`expire_date` 不變（原本把未送欄位寫成 NULL → 500）。
  - `test_patch_own_code_ok`（送自己的代碼 → 200；原本 409）；`test_patch_code_taken_is_409`。
  - `test_patch_amount_with_reserved_is_409`（`make_coupon(user, status=-1)` 並以 DB 綁 `order_id` → 改金額 409 共用約定訊息、`discount` 不變）；`test_patch_amount_with_used_is_409`（`status=1`）；`test_patch_amount_with_only_unused_ok`（`status=0` → 200、`discount` 更新）；`test_patch_description_and_end_date_on_applied_ok`。
  - **Review Focus 1** `test_patch_same_amount_on_applied_coupon_ok`：`status=-1` 的券，送四欄（金額與現值相同、說明不同）→ 200、說明更新。
  - `test_patch_amount_waits_for_reservation_then_409`：holder 以 `reserveDiscount` 的寫法 `SELECT user_coupon_id FROM user_coupon WHERE user_id = %s AND coupon_id = %s FOR UPDATE` 後 `UPDATE … SET status = -1, order_id = <自建訂單>` 不提交 → 背景 PATCH 金額 → `blocked_queries` 含 `FROM public."user_coupon"` 且以 `FOR UPDATE` 結尾 → commit → 409、`discount` 不變。
  - `test_reservation_waits_for_amount_patch_then_uses_new_amount`：`ready_order` 之前先綁 `make_coupon(user, discount=100)`（status 0）；holder 扮演 PATCH：`coupon` `FOR UPDATE`、該券全部 `user_coupon` `FOR UPDATE`、`UPDATE coupon SET discount = 50` 不提交 → 背景 `preview(…, {"type": "coupon", "coupon_id": …})` → `blocked_queries` 含 `FROM public."user_coupon"` 且以 `FOR UPDATE` 結尾（`utils/trade.js:303`）→ commit → preview 200、`money.payable == price - 50`。
  - `test_patch_amount_waits_for_assign_insert`：holder INSERT 該券的新 `user_coupon`（status 0）不提交 → 背景 PATCH 金額 → `blocked_queries` 含 `FROM public."coupon"` 且以 `FOR UPDATE` 結尾 → commit → 200。
  - `test_delete_unassigned_ok`；`test_delete_assigned_coupon_is_409_nothing_deleted`（兩張、其一已綁 → 409、`blocked == [該券]`、兩張都在）；`test_delete_waits_for_assign_then_409`（holder INSERT `user_coupon` 不提交 → 背景 DELETE → `blocked_queries` 含 `FROM public."coupon"` 且以 `FOR UPDATE` 結尾 → commit → 409）；`test_assign_waits_for_delete_then_404`（holder `coupon` `FOR UPDATE` 並 DELETE 不提交 → 背景指派 → `blocked_queries` 含 `INSERT INTO public."user_coupon"` → commit → 404 `查無此優惠卷`，不是 500）；`test_assign_waits_for_same_binding_then_409`（holder INSERT 同一 `(user, coupon)` 不提交 → 背景指派 → `blocked_queries` 含 `INSERT INTO public."user_coupon"` → commit → 409 `部分會員已綁定此優惠券`、只有 1 列）；`test_assign_duplicate_user_ids_is_400`（同一 user_id 兩次 → 400 `會員清單不可重複`）；`test_expiry_waits_for_coupon_lock_then_200`（holder `SELECT … FROM coupon WHERE coupon_id = %s FOR UPDATE` 不提交 → 背景改期限 → `blocked_queries` 含 `FROM public."coupon"` 且以 `FOR UPDATE` 結尾 → commit → 200、`expire_date` 已更新）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_coupons.py tests/test_permission_matrix.py -v --tb=short`；七支 holder 測試 `test_patch_amount_waits_for_reservation_then_409`、`test_reservation_waits_for_amount_patch_then_uses_new_amount`、`test_patch_amount_waits_for_assign_insert`、`test_delete_waits_for_assign_then_409`、`test_assign_waits_for_delete_then_404`、`test_assign_waits_for_same_binding_then_409`、`test_expiry_waits_for_coupon_lock_then_200` 各跑 10 次（`for t in <上列七支>; do for i in $(seq 10); do uv run pytest tests/test_admin_coupons.py::$t -q --tb=line; done; done`）。預期紅：部分更新 500、自己的代碼 409、已綁定券改金額 200、DELETE 有綁定時 500、指派競爭 200（`ON CONFLICT`）或 500、所有 holder 測試不等鎖；`test_patch_amount_with_only_unused_ok`、`test_delete_unassigned_ok` 可能已綠（回歸測試）。存 `task-6-red.txt`，commit 總覽 `test: 優惠券部分更新、已套用券不可改金額、刪除與指派的交易與競爭 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docs/lock-order.md` 寫 N1（`coupon` `FOR UPDATE` → `user_coupon` `ORDER BY user_coupon_id FOR UPDATE` → UPDATE `coupon`；不成環：持有 `user_coupon` 列鎖的其他路徑（`reserveDiscount`、解除綁定、結算、退款）都不再請求 `coupon` 的列鎖，指派的 INSERT 只取 `coupon` 的 KEY SHARE 且自己的新列對別人不可見）、N2、N3（寫明 `user_ids` 去重並排序後 INSERT，FK 檢查對 `user` 依遞增 `user_id` 取 KEY SHARE）、N8（批次改期限：`coupon` 依 `coupon_id` 遞增 `FOR UPDATE`，之後只 UPDATE 同批列）。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest tests -q`。突變：拿掉 `user_coupon` 的 `FOR UPDATE` → `test_patch_amount_waits_for_reservation_then_409` 紅；拿掉 `coupon` 的 `FOR UPDATE` → `test_patch_amount_waits_for_assign_insert` 紅；「值不同才鎖」改成「有送就擋」→ `test_patch_same_amount_on_applied_coupon_ok` 紅；拿掉改期限的 `FOR UPDATE` 預鎖 → `test_expiry_waits_for_coupon_lock_then_200` 紅。N8 的 `ORDER BY coupon_id` 與 D23 的 `user_ids` 排序沒有決定性測試（只由審查確認），Task 18 報告附錄 B 註明。commit backend `fix: 優惠券部分更新、已套用或已使用的券不可改金額、刪除與指派改為交易並處理競爭 🟢`；總覽 `docs: 上鎖順序新增優惠券修改、刪除與指派`。

## 第三批：三個後台頁與收進的前端待辦

### Task 7: 後台促銷頁（雙審）

**Files:**
- Create: `frontend/src/views/admin/manage/promotionsPage.vue`、`e2e/test_admin_promotions.py`
- Modify: `frontend/src/router/index.js`（`promotions` 路由）、`utils/adminMenu.js`（`promotions` 項目）、`utils/api.js`、`e2e/test_admin_access.py:18-23`（GC17：`MENU_BY_ROLE` 的 `admin`、`marketing`、`support` 加 `promotions`）

**Interfaces:**
- Consumes：Task 2 的 API。
- Produces（`api.js`）：`get_admin_promotions({ keyword, page = 1, limit = 20 })`、`get_promotion_tours({ keyword, page = 1, limit = 20 })`、`post_promotions({ tourIds, discountPercent, startDate, endDate })`、`delete_promotions(tourIds)`；空 `keyword` 不送；錯誤走 `tradeRequest`。
- Produces（頁面）：標題 `促銷管理`；列表 `admin-promotion-row`（行程名稱、折扣百分比、期間、促銷價）、關鍵字、`上一頁`／`下一頁`／`共 N 筆`；`can('promotion:write')` 時顯示 `新增促銷`、`編輯`、`刪除`；新增／編輯表單以 `get_promotion_tours` 列出可勾選的 `admin-promo-tour-option`（含下架行程，標示 `已下架`），欄位 `折扣百分比`、`開始日期`、`結束日期`（`<input type="date">`），`儲存` 成功 Swal `已儲存`；刪除先 Swal 確認。

- [ ] **Step 1: 寫紅燈測試**（`e2e/test_admin_promotions.py`）：`test_marketing_creates_promotion_for_offshelf_tour(page, make_user, make_tour)`（`make_tour(status=2)` 也出現在挑選清單、勾選後儲存 → 列表出現、DB 折扣正確）；`test_edit_promotion_percent_updates_member_price(page, db, make_user, make_tour)`（上架行程 price 1000、期間「開始＝台北昨天、結束＝台北明天」（避開 D3 的 8 小時差）→ 改 20% → 以 `requests` 打會員端 `GET /api/v1/user/product/search/<tour_id>`，回應中的 `promotion.promo_price == 800`）；`test_delete_promotion_keeps_change_notice(page, db, …)`（DB 先建異動 → UI 刪促銷 → 異動列仍在）；`test_support_sees_promotions_read_only(page, make_user)`（無 `新增促銷`、`刪除`）；`test_product_manager_cannot_open_promotions(page, make_user)`（直接開 → `**/#/admin/manage/dashboard`）。`MENU_BY_ROLE` 依 Files 修改。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_admin_promotions.py e2e/test_admin_access.py -v --tb=short`。預期紅：路由與選單不存在。存 `task-7-red.txt`，commit 總覽 `test: 後台促銷頁 E2E 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint（本 Task 的 `.vue` 與 `api.js`、`router/index.js`、`adminMenu.js`）0 error；`grep -n "v-html" src/views/admin/manage/promotionsPage.vue` 0 筆。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest e2e -q`。突變：`promotions` 選單項目的 `permission` 改成 `promotion:write` → `test_dashboard_shows_role_and_menu[support]` 紅。commit frontend `feat: 後台促銷管理頁 🟢`。

### Task 8: 後台異動通知頁（雙審）

**Files:**
- Create: `frontend/src/views/admin/manage/changeInfoPage.vue`、`e2e/test_admin_changeinfo.py`
- Modify: `router/index.js`、`utils/adminMenu.js`（`changeinfo`）、`utils/api.js`、`e2e/test_admin_access.py:18-23`（GC17：四個角色中 `admin`、`product_manager`、`support` 加 `changeinfo`）

**Interfaces:**
- Consumes：Task 3 的 API。
- Produces（`api.js`）：`get_change_info({ keyword, hasChange, page = 1, limit = 20 })`（`hasChange` 為 `true`／`false`／`undefined`，`undefined` 不送；`page`、`limit`、`lang: 'zh-TW'` 一律送）、`post_change_info(tourIds, message)`、`patch_change_info(tourIds, message)`、`delete_change_info(tourIds)`。
- Produces（頁面）：標題 `異動通知`；列表 `admin-changeinfo-row`（行程名稱、上下架、異動內容以 `white-space: pre-line` 顯示）、`是否有異動` 下拉（全部／有／無）、關鍵字、分頁；`can('changeinfo:write')` 時：沒有異動的列顯示 `新增異動`、有的顯示 `編輯`、`刪除`；表單為 `<textarea>`。

- [ ] **Step 1: 寫紅燈測試**（`e2e/test_admin_changeinfo.py`）：`test_pm_adds_multiline_change_notice(page, db, make_user, make_tour)`（內容 `第一行\n<b>第二行</b>` → 列上 `inner_text` 有兩行、`<b>第二行</b>` 以文字出現、該列內 `b` 元素數為 0；DB 原樣）；`test_has_change_filter(page, db, make_user, make_tour)`（兩個標題含專屬關鍵字的行程 A、B，以 DB 只給 A 建異動 → 搜尋關鍵字＋選「有」→ `admin-changeinfo-row` 恰 1 列且含 A 的標題；選「無」→ 恰 1 列且含 B 的標題；選「全部」→ 2 列）；`test_pm_edits_and_deletes_change_notice(page, db, make_user, make_tour)`（行程同時有促銷與異動 `舊內容`；先記下促銷列的 `notification_id`、`discount`、`promo_price`、`updated_at` → UI 編輯為 `新內容` → DB `change_desc == '新內容'`、該列 `新內容` 可見 → UI 刪除並確認 → DB 該行程 `異動` 0 筆、列上顯示 `新增異動` → 促銷列四個值與編輯前完全相同）；`test_support_sees_changeinfo_read_only(page, make_user)`；`test_marketing_cannot_open_changeinfo(page, make_user)`。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_admin_changeinfo.py e2e/test_admin_access.py -v --tb=short`。預期紅：路由、選單與頁面不存在（`test_marketing_cannot_open_changeinfo` 可能因路由不存在落到 not-found 而紅）；`test_admin_access.py` 中未改動的測試為回歸測試。存 `task-8-red.txt`，commit 總覽 `test: 後台異動通知頁 E2E 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint 0 error；`v-html` 0 筆。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest e2e -q`。突變：異動內容改用 `v-html` 呈現 → `test_pm_adds_multiline_change_notice` 紅（還原後再跑 `grep` 確認 0 筆）。commit frontend `feat: 後台異動通知頁 🟢`。

### Task 9: 後台優惠券頁（雙審）

**Files:**
- Create: `frontend/src/views/admin/manage/couponsPage.vue`、`e2e/test_admin_coupons.py`
- Modify: `router/index.js`、`utils/adminMenu.js`（`coupons`）、`utils/api.js`、`e2e/test_admin_access.py:18-23`（GC17：`admin`、`marketing`、`support` 加 `coupons`）

**Interfaces:**
- Consumes：Task 5、6 的 API；`get_admin_members`（指派時搜尋會員，`member:read`）。
- Produces（`api.js`）：`get_admin_coupons({ coupon, page = 1, limit = 20 })`、`post_admin_coupon({ code, discountAmount, description, endDate })`、`patch_admin_coupon(couponId, fields)`、`patch_coupon_expiry(couponIds, endDate)`、`delete_admin_coupons(couponIds)`、`post_assign_coupon(code, userIds)`；日期送 `${YYYY-MM-DD}T23:59:59`（不帶時區）。
- Produces（頁面）：標題 `優惠券管理`；列表 `admin-coupon-row`（勾選框、代碼、折抵金額、說明（`pre-line`）、到期日）、代碼搜尋、分頁；`can('coupon:write')` 時顯示 `新增優惠券`、`編輯`、`批次改期限`、`刪除`、`指派`；編輯表單送四欄（金額未改也送，由後端判斷，Review Focus 1）；刪除 409 時 Swal 顯示後端訊息；指派以會員關鍵字搜尋後勾選。

- [ ] **Step 1: 寫紅燈測試**（`e2e/test_admin_coupons.py`）：`test_marketing_creates_and_assigns_coupon(page, db, make_user)`（代碼 `P4` 開頭 → 列表出現；搜尋新會員 email 勾選指派 → DB 有 `user_coupon`）；**Review Focus 1** `test_edit_applied_coupon_description_ok(page, db, make_user, make_tour, make_order, make_coupon)`（`status=-1` 的券只改說明 → 成功、DB 說明更新）；`test_edit_applied_coupon_amount_shows_409(page, …)`（改金額 → Swal 含 `不能修改折抵金額`、DB 不變）；`test_delete_assigned_coupon_shows_reason(page, …)`；`test_batch_expiry(page, db, make_user, make_coupon)`（勾兩張自建券 → `批次改期限` 選某日 → 兩張的 `expire_date` 皆為該日 `23:59:59`、未勾的第三張不變）；`test_support_sees_coupons_read_only(page, make_user)`。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_admin_coupons.py e2e/test_admin_access.py -v --tb=short`。預期紅：路由、選單與頁面不存在，全部新測試紅；`MENU_BY_ROLE` 改過的三個角色紅。存 `task-9-red.txt`，commit 總覽 `test: 後台優惠券頁 E2E 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint 0 error；`v-html` 0 筆。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest e2e -q`。突變：編輯時不送 `description` → `test_edit_applied_coupon_description_ok` 紅。commit frontend `feat: 後台優惠券管理頁 🟢`。

### Task 10: API 回 403 時重取權限並更新選單（單審；P6a B.2 #22）

**Files:**
- Modify: `frontend/src/utils/api.js:55-82`（response interceptor）、`e2e/test_admin_access.py`

**Interfaces:**
- Consumes：`refreshUserStatus()`（`api.js:808`）。
- Produces：interceptor 在 `error.response?.status === 403`、請求帶 `Authorization`、URL 以 `apiUrl_admin` 開頭時，`await refreshUserStatus()` 後再 `Promise.reject(error)`（錯誤框照舊由 `tradeRequest` 顯示）；`login/status` 本身不觸發（`isAuthExempt`）；不導頁。

- [ ] **Step 1: 寫紅燈測試**（`e2e/test_admin_access.py`）：`test_403_refreshes_menu_without_reload(page, db, make_user, make_tour)`：`product_manager` 開 `#/admin/manage/change-info`、列表載入完成 → 以 DB 把他改成 `marketing` → 在某列按 `新增異動`、填內容、`儲存` → 回應 403、Swal 含 `您沒有權限進行此操作` → 關閉後（不 reload）選單沒有 `admin-menu-changeinfo`、有 `admin-menu-promotions`；以 `page.expect_response` 確認 403 之後有一次 `GET …/login/status`。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_admin_access.py -k 403 -v --tb=short`。預期紅：選單不變。存 `task-10-red.txt`，commit 總覽 `test: 後台 403 後重取權限、選單即時更新 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint 0 error。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest e2e -q`。突變：拿掉 `await refreshUserStatus()` → 紅。commit frontend `feat: 後台 API 回 403 時重新取得權限 🟢`。

### Task 11: 後台訂單「已逾時」篩選改用衍生狀態（雙審：跨 backend／frontend；P6a spec §13 第 12 點）

**Files:**
- Modify: `backend/src/utils/Validator/adminOrders_Validator.js:6-20`、`controllers/admin.js:390-459`（`get_adminOrders` 的 `filtered`）、`frontend/src/views/admin/manage/ordersPage.vue:57-69`、`tests/test_admin_orders.py`、`e2e/test_admin_orders.py:325-326`（GC17：`["-1", "0"]` → `["pending"]`；同段 `共 19 筆` 若因測試資料的逾時判斷改變，照實更新並註明）

**Interfaces:**
- Produces（validator）：`payment_status` 逗號清單的每一項 ∈ `{-1,0,1,2,3,4,pending,overdue}`，訊息沿用 `「訂單狀態」不是系統提供的選項`。數字項的語意不變（原始 `payment_status`）。
- Produces（SQL）：各項以 OR 合併：數字 → `o.payment_status = ANY($數字)`；`pending` → `o.payment_status IN (-1, 0) AND (<付款進行中> OR now() < <期限>)`；`overdue` → `o.payment_status = 4 OR (o.payment_status IN (-1, 0) AND NOT <付款進行中> AND now() >= <期限>)`；`<期限>`、`<付款進行中>` 用 `utils/trade.js` 的 `orderDeadlineSql('o.created_at', '$1')`、`paymentInProgressSql('o.order_id', '$2')`（與 `orderRead.js::orderColumns` 同一段 SQL）。
- Produces（前端）：`STATUS_OPTIONS` 的 `pending.values = ['pending']`、`expired` 改 `{ key: 'expired', label: '已逾時', values: ['overdue'] }`（移除 `title`）；註解改為現況。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_admin_orders.py`，會員以 email `keyword` 隔離）：`test_admin_orders_overdue_filter_includes_derived`（-1 訂單 `created_at` 61 分鐘前、4 訂單、剛建的 -1 訂單 → `payment_status=overdue` 回前兩張）；`test_admin_orders_pending_filter_excludes_overdue`（同一組 → `pending` 只回剛建的那張）；**Review Focus 4** `test_admin_orders_in_progress_past_deadline_stays_pending`（`ready_order`＋`start_payment` 後以 DB 把 `orders.created_at` 改為 61 分鐘前、付款紀錄仍在交易時限內 → `pending` 有它、`overdue` 沒有、列表 `is_overdue is False`）；`test_admin_orders_numeric_status_unchanged`（回歸測試：`payment_status=-1,0` 仍含逾時未結轉者）；`test_admin_orders_bad_status_token_is_400`（`overdu` → 400）。E2E 依 Files 改一處，並在 `e2e/test_admin_orders.py` 新增 `test_overdue_option_sends_overdue(page, db, make_user, make_tour, make_order)`（同一會員一張 61 分鐘前的 -1 訂單與一張剛建的 -1 訂單，以 email 搜尋 → 只勾 `已逾時` → 該次列表請求 `payment_status == ['overdue']`、`admin-order-row` 恰 1 列且是逾時那張、狀態文字 `已逾時`）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_admin_orders.py e2e/test_admin_orders.py -v --tb=short`。預期紅：`pending`／`overdue` 被 validator 拒絕（400）的四支 API 測試、改過的 E2E 斷言；`test_admin_orders_numeric_status_unchanged` 為回歸測試。存 `task-11-red.txt`，commit 總覽 `test: 訂單已逾時與待付款篩選改用衍生狀態 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint 0 error。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest tests -q` 與 `uv run pytest e2e -q`。突變：`pending` 拿掉 `<付款進行中> OR` → Review Focus 4 測試紅。commit backend `fix: 後台訂單篩選新增 pending／overdue 衍生狀態 🟢`；frontend `fix: 訂單篩選的待付款與已逾時改用衍生狀態 🟢`。

## 第四批：FAQ（網站管理）

### Task 12: faq:write 權限、V11 faq 表與初始資料、FAQ API（雙審：權限表＋migration＋新 router）

**Files:**
- Create: `backend/migrations/V11__p6b_faq.sql`、`backend/src/routes/faq.js`、`routes/faq_admin.js`、`controllers/faq.js`、`middlewares/faq/index.js`、`utils/Validator/faq_Validator.js`、`tests/test_faq.py`
- Modify: `backend/src/utils/permissions.js`（`faq:write` 加在 `admin` 與 `support` 陣列末尾）、`server.js`（`app.use(\`/api/${version}/faq\`, faqRouter)`、`app.use(\`/api/${version}/admin/faq\`, faqAdminRouter)`）、`tests/permission_table.py`（`_ALL` 加 `faq:write`、`admin` 與 `support` 加）、`tests/test_permissions.py:20`（GC17：`== 14` → `== 15`；並加 `faq:write` 只在 admin 與 support 的斷言）、`tests/test_permission_matrix.py`（`faq.*` 5 列、`mounts`、`FINGERPRINT_TABLES` 加 `faq`）、`tests/conftest.py`（`purge_leftover_test_data` 加 faq；新增 `make_faq`）、`e2e/conftest.py`（匯出 `make_faq`）、`tests/dbfactory.py`（`DEFAULTS["faq"]`）、`tests/test_migrations.py`、`tests/test_validator_sweep.py`、`docs/db-contract.md`（V11 節）、`docs/lock-order.md`（N4）
- GC17：`test_permissions.py:20`；`test_migrations.py` `_v1_to_v10 → _v1_to_v11`；`FINGERPRINT_TABLES`；`mounts`。

**Interfaces:**
- Produces（V11）：`CREATE TABLE faq (faq_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(), category VARCHAR(50) NOT NULL, question VARCHAR(200) NOT NULL, answer TEXT NOT NULL, sort_order INT NOT NULL, is_published BOOLEAN NOT NULL DEFAULT true, created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP)`；trigger 照 `V2__tripeasy_trigger.sql:82-85` 的寫法；初始 7 筆（分類字串逐字複製 `frontend/src/views/admin/manage/serviceSetting.vue:107-110`；題目與答案去掉 `Q : `、`A : ` 前綴，其餘逐字；行程安排兩題依答案改寫題目）：

  | category | sort_order | question | answer（`serviceSetting.vue` 行） |
  |---|---|---|---|
  | `🧭 行程安排相關` | 1 | `出發前會提供完整的每日行程表嗎？` | `:114`（以 `是的，` 開頭） |
  | `🧭 行程安排相關` | 2 | `行程中可以脫隊或自行調整安排嗎？` | `:115` |
  | `✈️ 交通與接送` | 1 | `是否提供機票與接送服務？` | `:118` |
  | `✈️ 交通與接送` | 2 | `需要準備什麼證件或旅遊文件？` | `:119` |
  | `💳 報名與付款` | 1 | `報名付款方式有哪些？是否支援分期？` | `:122` |
  | `💳 報名與付款` | 2 | `報名後可以取消或更改日期嗎？` | `:123` |
  | `🛡 旅遊安全與保險` | 1 | `有沒有提供旅遊保險？需另外加購嗎？` | `:126` |

  「提出問題」分類不搬。
- Produces（validator）：`createFaqSchema`：`category`（trim、1–50、`NO_CONTROL_CHARS`）、`question`（trim、1–200、`NO_CONTROL_CHARS`）、`answer`（trim、1–2000、`MULTILINE_TEXT`）、`is_published`（boolean，選填，預設 true）；`updateFaqSchema`：同欄位皆選填、`.or(...)` 至少一個（`請至少填寫一個欄位進行更新`）；`faqIdSchema`：`faq_id` UUIDv4；`reorderFaqSchema`：`{ category: 必填（同 create）, faq_ids: UUIDv4[1..200] }`。
- Produces（API）：
  - `GET /api/v1/faq`（公開）：`SELECT faq_id, category, question, answer FROM public."faq" WHERE is_published ORDER BY category, sort_order, created_at, faq_id`；`dbdata = [...]`。
  - `GET /admin/faq`：同排序，全部欄位（含 `sort_order`、`is_published`、`created_at`、`updated_at`），`dbdata = [...]`。
  - `POST /admin/faq`：`sort_order = COALESCE(MAX(sort_order) FILTER (WHERE category = $c), 0) + 1`；201 `新增成功`，`dbdata` 為新列。
  - `PATCH /admin/faq/order`（**在 `router.patch('/:faq_id')` 之前宣告**）：交易；`SELECT faq_id FROM public."faq" WHERE category = $1 ORDER BY faq_id FOR UPDATE`；`faq_ids` 有重複、或集合不等於鎖到的集合 → ROLLBACK、409 `排序清單與目前資料不符，請重新整理`；否則依陣列順序 `sort_order = index + 1`；200 `排序已更新`。
  - `PATCH /admin/faq/:faq_id`：只更新有送的欄位；`category` 改變時 `sort_order` 改為新分類的最大值＋1；查無 404 `查無此常見問題`；200 `更新成功`，`dbdata` 為更新後的列。
  - `DELETE /admin/faq/:faq_id`：查無 404；200 `刪除成功`。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_faq.py`；寫入一律 `make_user(role="support")`，分類 `p6b-<uuid8>`）
  - 權限：改 `test_permissions.py:20`；`test_faq_write_only_admin_and_support`（`EXPECTED` 中有 `faq:write` 的角色恰為 admin、support）；既有 `test_backend_permissions_match_expected` 會因後端缺 `faq:write` 變紅。
  - migration：`test_flyway_applied_v1_to_v11`；`test_faq_initial_rows(db)`（`WHERE NOT starts_with(category, 'p6b-')` 恰 7 筆，`(category, sort_order, question)` 等於上表、皆 `is_published`、答案不以 `A : ` 開頭、`行程安排相關` 第 1 題的答案以 `是的，` 開頭）；`test_faq_updated_at_trigger(tx)`。
  - 公開：`test_public_faq_only_published_sorted`（自建分類 3 筆、其一 `is_published=false` → 公開列表中該分類只有 2 筆且依 `sort_order`；每個分類在結果中是連續的一段）；`test_public_faq_needs_no_token`。
  - 後台：`test_admin_list_includes_unpublished`；`test_create_appends_sort_order`（同分類連建 3 筆 → 1、2、3）；`test_create_validation`（`category`／`question` 含 `\u0000` → 400 對應訊息；`answer` 含 `\n` → 201、含 `\u0007` → 400；`question` 201 字 → 400）；`test_patch_partial`；`test_patch_empty_body_is_400`；`test_patch_change_category_appends`；`test_patch_unknown_is_404`；`test_delete_ok`；`test_delete_unknown_is_404`；`test_bad_uuid_is_400`（`「常見問題」編號格式不正確`）。
  - 重排：`test_reorder_category`（3 筆反轉 → `sort_order` 依新順序 1..3；另一個 `p6b-` 分類不變）；**Review Focus 5** `test_reorder_rejects_mismatched_ids`（parametrize：少一個、重複一個、混入別分類的 id、混入隨機 uuid → 409、該分類每筆 `sort_order` 不變）；`test_reorder_waits_for_row_lock_then_ok`（holder 對該分類某列 `FOR UPDATE` 不提交 → 背景重排 → `blocked_queries` 含 `FROM public."faq"` 且以 `FOR UPDATE` 結尾 → commit → 200）。
  - 矩陣（5 列、`mounts`）、sweep（`faq.create`、`faq.update`、`faq.id`、`faq.reorder` targets；scan 加 `faq`）。`make_faq` 在本步加入；**`purge_leftover_test_data` 的 faq 刪除與 `FINGERPRINT_TABLES` 加 `faq` 放到 Step 3 與 V11 一起**（表不存在時 session 開頭的 purge 會讓整輪測試出錯）。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_faq.py tests/test_permissions.py tests/test_migrations.py tests/test_permission_matrix.py tests/test_validator_sweep.py -v --tb=short`。預期紅：`faq` 表與路由不存在的所有測試、`len(ALL_PERMISSIONS) == 15` 之後後端缺 `faq:write` 的 `test_backend_permissions_match_expected`、矩陣新列與涵蓋測試；`test_faq_write_only_admin_and_support` 只測預期表，預期綠。存 `task-12-red.txt`，commit 總覽 `test: FAQ 權限、資料表、公開與後台 API、重排 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docker compose run --rm flyway`；`docs/lock-order.md` N4；`tests/conftest.py` 的 purge 與 `FINGERPRINT_TABLES`（總覽，併入綠燈 commit）。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest tests -q`。突變：`/order` 宣告移到 `/:faq_id` 之後 → `test_reorder_category` 紅；拿掉重複 id 檢查 → `test_reorder_rejects_mismatched_ids[duplicate]` 紅。commit backend `feat: FAQ 資料表與初始資料、公開與後台 API、faq:write 權限 🟢`；總覽 `docs: 契約記錄 V11、上鎖順序新增 FAQ 重排`。

### Task 13: 後台網站管理頁、前台 FAQ 頁、頁尾連結（雙審）

**Files:**
- Create: `frontend/src/views/front/faqPage.vue`、`e2e/test_admin_faq.py`
- Modify: `frontend/src/views/admin/manage/websiteSetting.vue`（整檔改寫）、`router/index.js`（`website` 的 meta、前台 `faq`）、`utils/adminMenu.js`（`website`）、`utils/api.js`、`components/FooterComponent.vue:21-25`、`e2e/test_admin_access.py:18-23`（GC17：`admin`、`support` 加 `website`）、`e2e/test_admin_access.py:70-89`（GC17：`test_only_admin_can_open_website_and_service` 的 `website` 情境改為「admin 與 support 可開、標題 `網站管理`；product_manager、marketing 導回儀表板」；`WEBSITE_HEADING` 改 `網站管理`；`service` 情境留到 Task 17）

**Interfaces:**
- Consumes：Task 12 的 API。
- Produces（`api.js`）：`get_faqs()`（公開，不帶 token）、`get_admin_faqs()`、`post_admin_faq({ category, question, answer, isPublished })`、`patch_admin_faq(faqId, fields)`、`delete_admin_faq(faqId)`、`patch_faq_order(category, faqIds)`。
- Produces（後台頁）：標題 `網站管理`；依分類分組的 `admin-faq-row`（問題、答案 `pre-line`、發佈開關、`上移`／`下移`（分類內第一筆無上移、最後一筆無下移，送該分類完整 id 順序）、`編輯`、`刪除`）；`新增常見問題` 表單（分類可選既有或輸入新分類、問題、答案 textarea、是否發佈）。
- Produces（前台 `/faq`）：標題 `常見問題`；依分類（以 API 回傳中首次出現的順序）分組的 `faq-category`，各含 `faq-item`（問題與答案，答案 `white-space: pre-line`）。頁尾 `<router-link :to="{ name: 'faq' }">常見問題</router-link>`。

- [ ] **Step 1: 寫紅燈測試**（`e2e/test_admin_faq.py`）：`test_support_creates_faq_and_public_page_shows_it(page, browser, make_user)`；`test_unpublished_faq_hidden_on_public_page`；`test_move_down_reorders_public_page`；`test_footer_faq_link_opens_faq_page(page)`（首頁頁尾 `常見問題` → `**/#/faq`、看得到 7 筆初始題目中的 `是否提供機票與接送服務？`）；`test_faq_answer_plain_text_keeps_newlines`（答案 `第一行\n<b>第二行</b>` → 兩行、`b` 元素 0 個）；`test_marketing_cannot_open_website`。GC17 依 Files。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_admin_faq.py e2e/test_admin_access.py -v --tb=short`。預期紅：網站管理頁仍是佔位、`/faq` 不存在、頁尾沒有連結、改過的 `MENU_BY_ROLE` 與 website 情境（support 被導回儀表板）。存 `task-13-red.txt`，commit 總覽 `test: 後台網站管理（FAQ）與前台 FAQ 頁 E2E 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint 0 error；`grep -n "v-html" src/views/admin/manage/websiteSetting.vue src/views/front/faqPage.vue` 0 筆。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest e2e -q`。突變：前台答案改用 `v-html` 呈現 → `test_faq_answer_plain_text_keeps_newlines` 紅；`上移`／`下移` 送出的 id 順序不交換 → `test_move_down_reorders_public_page` 紅。commit frontend `feat: 後台網站管理（FAQ）、前台常見問題頁、頁尾連結恢復 🟢`。

## 第五批：客服回覆

### Task 14: V12 service_ticket、會員送出問題（雙審：migration＋共用 fixture）

**Files:**
- Create: `backend/migrations/V12__p6b_service_ticket.sql`、`backend/src/routes/service.js`、`controllers/service.js`、`middlewares/service/index.js`、`utils/Validator/service_Validator.js`、`tests/test_service.py`
- Modify: `server.js`（`app.use(\`/api/${version}/user/service\`, serviceRouter)`）、`tests/conftest.py:138-157`（`USER_FK_TABLES` 加 `"service_ticket"`（放在 `"orders"` 之前）；`delete_user` 在迴圈前加 `DELETE FROM service_ticket WHERE replied_by = %s`）、`tests/test_member_auth.py:61-89`（GC17：`test_delete_user_clears_all_fk_tables` 加一筆該會員的 ticket 與一筆「別人的 ticket、`replied_by` = 該會員」，刪除後兩筆都不在）、`tests/dbfactory.py`（`DEFAULTS["service_ticket"] = {"subject": "p6b-測試", "message": "內容", "status": 0}`）、`tests/test_permission_matrix.py`（`FINGERPRINT_TABLES` 加 `service_ticket`）、`tests/test_migrations.py`、`tests/test_validator_sweep.py`、`docs/db-contract.md`（V12 節）、`docs/lock-order.md`（N5；§12 `:221` 與例外 1 `:338` 的 `user` 鎖清單）

**Interfaces:**
- Produces（V12）：`CREATE TABLE service_ticket (ticket_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(), user_id UUID NOT NULL REFERENCES "user"(user_id), subject VARCHAR(100) NOT NULL, message TEXT NOT NULL, status SMALLINT NOT NULL DEFAULT 0, reply TEXT NULL, replied_by UUID NULL REFERENCES "user"(user_id), replied_at TIMESTAMP NULL, mail_status VARCHAR(10) NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, CONSTRAINT service_ticket_status_check CHECK (status IN (0, 1)), CONSTRAINT service_ticket_mail_status_check CHECK (mail_status IN ('sent', 'failed')))`。
- Produces（validator）：`createTicketSchema`：`subject`（trim、1–100、`NO_CONTROL_CHARS`）、`message`（trim、1–2000、`MULTILINE_TEXT`）。
- Produces（API）：`POST /api/v1/user/service/tickets`（`auth, authRole('User'), mw.postTicket, controller.post_ticket`）：交易；「客服單鎖」的會員送出寫法；`SELECT count(*) FROM public."service_ticket" WHERE user_id = $1 AND status = 0` ≥ 5 → ROLLBACK、429；INSERT；201，`dbdata = { ticket_id }`。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_service.py`；主旨 `p6b-` 開頭）
  - migration：`test_flyway_applied_v1_to_v12`；`test_service_ticket_checks(tx)`（`status=2`、`mail_status='x'` → `CheckViolation`）。
  - `test_member_submits_ticket`（201、訊息、DB：`status 0`、`reply`／`replied_by`／`replied_at`／`mail_status` 皆 NULL、`message` 含 `\n` 原樣）；`test_guest_is_401`；`test_staff_cannot_submit_ticket`（parametrize 四個工作人員角色 → 403）。
  - `test_ticket_validation`（`subject` 含 `\u0000`、101 字、空白；`message` 含 `\u0007`、2001 字 → 400 對應訊息）。
  - `test_sixth_pending_ticket_is_429`（連送 5 筆 201、第 6 筆 429；以 DB 把其中一筆設 `status = 1, reply = 'x', replied_at = now()` → 再送 201）。
  - `test_ticket_limit_waits_for_user_lock_then_429`：先以 API 送 4 筆；holder `SELECT … FROM "user" WHERE user_id = %s FOR NO KEY UPDATE` 後 INSERT 第 5 筆不提交 → 背景送出 → `blocked_queries` 含 `FROM public."user"` 且以 `FOR NO KEY UPDATE` 結尾 → commit → 429、待回覆共 5 筆。
  - GC17：本步只改 `tests/test_member_auth.py::test_delete_user_clears_all_fk_tables`（新增的 insert 在 V12 前找不到表，紅）。**`tests/conftest.py` 的 `USER_FK_TABLES`／`delete_user` 與 `FINGERPRINT_TABLES` 加 `service_ticket` 放到 Step 3 與 V12 一起**（表不存在時 `delete_user` 會讓所有 `make_user` 的 teardown 出錯）；`test_user_fk_tables_list_is_complete` 在套用 V12、尚未改 `USER_FK_TABLES` 的瞬間會紅，Step 3 一起改完即綠。
  - sweep：`service.create` target；scan 加 `service`。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_service.py tests/test_member_auth.py tests/test_migrations.py tests/test_validator_sweep.py -v --tb=short`。預期紅：`service_ticket` 與路由不存在的所有測試、`test_delete_user_clears_all_fk_tables`（新增的 insert 找不到表）；`test_user_fk_tables_list_is_complete` 為回歸測試（V12 前仍綠）。存 `task-14-red.txt`，commit 總覽 `test: 客服單資料表與會員送出（上限、鎖）🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docker compose run --rm flyway`；`tests/conftest.py` 的 `USER_FK_TABLES`、`delete_user`、`FINGERPRINT_TABLES`（總覽，併入綠燈 commit）；`docs/lock-order.md` §12（`:221`）與例外 1（`:338`）的 `user` 鎖清單加這條 `FOR NO KEY UPDATE` 與 INSERT `service_ticket` 的 `user_id` FK KEY SHARE；N5（只鎖該會員自己的 `user` 列 `FOR NO KEY UPDATE`，之後只 INSERT `service_ticket`；與結帳 `controllers/checkout.js:29` 同模式、只會排隊；換角色 `utils/roles.js:16` 鎖 admin 與目標列，本路徑取得後不再等任何鎖）。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest tests -q`。突變：拿掉 `user` 的 `FOR NO KEY UPDATE` → holder 測試紅（不等鎖、送出成功變成 6 筆）。commit backend `feat: 客服單資料表、會員送出問題（待回覆上限 5 筆）🟢`；總覽 `test: delete_user 清除客服單`、`docs: 契約記錄 V12、上鎖順序新增客服送出`。

### Task 15: 後台客服列表與明細、Mailpit helper 共用（雙審：共用 fixture＋改三處既有測試）

**Files:**
- Create: `backend/src/routes/service_admin.js`
- Modify: `backend/src/server.js`（`app.use(\`/api/${version}/admin/service\`, serviceAdminRouter)`）、`controllers/service.js`、`middlewares/service/index.js`、`utils/Validator/service_Validator.js`、`tests/test_service.py`、`tests/conftest.py`（Mailpit helper）、`e2e/conftest.py`（匯出 helper）、`tests/test_mail.py:9-24`、`tests/test_member_auth.py:446-459`、`e2e/test_member_flow.py:131-147`（GC17：三處各自的 Mailpit 輪詢改用共用 helper，斷言不變）、`tests/test_permission_matrix.py`（`service.list`、`service.detail`、`mounts`）、`tests/test_validator_sweep.py`

**Interfaces:**
- Produces（`tests/conftest.py`）：`mailpit_messages(address: str) -> list[dict]`（`GET {MAILPIT_BASE}/api/v1/search?query=to:<address>`，`raise_for_status`）；`wait_for_mail(address: str, count: int = 1, timeout: float = 10.0) -> list[dict]`（輪詢到至少 `count` 封或逾時，回傳當下的清單）；`mail_html(message_id: str) -> str`（`GET /api/v1/message/<id>` 的 `HTML`）。
- Produces（validator）：`ticketListSchema = pagingSchema.keys({ status: Joi.number().integer().valid(0, 1), keyword（同 members 的 keyword 規則） })`；`ticketIdSchema`：`ticket_id` UUIDv4。
- Produces（API，`requirePermission('service:reply')`）：
  - `GET /admin/service/tickets`：列表 SQL 形狀；`filtered` = `public."service_ticket" s JOIN public."user" u ON u.user_id = s.user_id`，`keyword` 比對 `s.subject` 或 `u.email`（`ILIKE … ESCAPE '\'`）；排序 `s.created_at DESC, s.ticket_id`；每筆 `{ ticket_id, subject, status, mail_status, created_at, replied_at, member: { name, email } }`。
  - `GET /admin/service/tickets/:ticket_id`：`{ ticket_id, subject, message, status, reply, replied_at, replied_by: { user_id, name } | null, mail_status, created_at, member: { user_id, name, email } }`；查無 404 `查無此客服單`。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_service.py`，`make_user(role="support")`）：`test_admin_list_filters_status_and_keyword`（兩筆專屬主旨、以 DB 把其一設為已回覆 → `status=0`／`1` 各回一筆、`total` 正確）；`test_admin_list_keyword_matches_member_email`；`test_admin_list_keyword_control_char_is_400`；`test_admin_list_page_past_end_keeps_total`；`test_admin_list_bad_status_is_400`；`test_admin_detail_has_member_name_and_email`；`test_admin_detail_unknown_is_404`；`test_admin_detail_bad_uuid_is_400`。三處 Mailpit 改寫（回歸測試，必須維持綠）。矩陣兩列、`mounts`；sweep `service.list`、`service.id`。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_service.py tests/test_mail.py tests/test_member_auth.py tests/test_permission_matrix.py tests/test_validator_sweep.py e2e/test_member_flow.py -v --tb=short`。預期紅：後台路由不存在、矩陣與涵蓋測試；三處 Mailpit 為回歸測試。存 `task-15-red.txt`，commit 總覽 `test: 後台客服列表與明細；Mailpit helper 共用 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest tests -q` 與 `uv run pytest e2e/test_member_flow.py -q`。突變：列表拿掉 `status` 篩選 → `test_admin_list_filters_status_and_keyword` 紅。commit backend `feat: 後台客服單列表與明細 🟢`；總覽 `test: Mailpit 輪詢改用共用 helper`。

### Task 16: 回覆與重寄：COMMIT 後寄信、HTML 跳脫、只寄一次、寄送失敗（雙審）

**Files:**
- Create: `backend/src/utils/serviceTicket.js`、`backend/src/utils/html.js`
- Modify: `backend/src/routes/service_admin.js`、`controllers/service.js`、`middlewares/service/index.js`、`utils/Validator/service_Validator.js`、`backend/.env.example`（加 `MAIL_DRIVER = smtp`、`SMTP_HOST = mailpit`、`SMTP_PORT = 1025`、`MAIL_FROM = no-reply@tripeasy.local`，註明本機用 Mailpit、部署改 `sendgrid`）、`tests/test_service.py`、`tests/test_permission_matrix.py`（`service.reply`、`service.resend`；`test_denied_valid_request_changes_nothing` 加 `service.reply` case：`marketing` 送有效回覆 → 403、ticket 仍 `status 0`、Mailpit 0 封）、`tests/test_validator_sweep.py`、`tests/conftest.py`（purge 刪除 `email = ''` 的會員）、`docs/lock-order.md`（N6、N7；§12 `:221` 與例外 1 `:338` 的 `user` 清單加回覆 UPDATE `replied_by` 的 FK KEY SHARE）

**Interfaces:**
- Produces（`utils/html.js`）：`escapeHtml(s: string) -> string`（`&`→`&amp;`、`<`→`&lt;`、`>`→`&gt;`、`"`→`&quot;`、`'`→`&#39;`）、`textToHtml(s: string) -> string`（`\r\n`、`\r` 先轉 `\n`，`escapeHtml` 後 `\n` → `<br>`）。
- Produces（`utils/serviceTicket.js`）：
  - `replyTicket(ticketId: string, operatorId: string, reply: string) -> Promise<{ ticket_id, status: 1, mail_status: 'sent' | 'failed' }>`：`pool.connect` → `BEGIN` → `SELECT s.status, s.subject, s.message, u.email, u.name FROM public."service_ticket" s JOIN public."user" u ON u.user_id = s.user_id WHERE s.ticket_id = $1 FOR UPDATE OF s`（查無 → `TradeError(404, '查無此客服單')`；`status <> 0` → `TradeError(409, '此問題已回覆')`）→ `UPDATE … SET reply, status = 1, replied_by, replied_at = now()` → `COMMIT` → **之後** `mailer.send({ to: u.email, subject: 'TripEasy 客服回覆：' + subject, html: replyMailHtml(...) })` → 成功 `UPDATE mail_status = 'sent'`、失敗 `'failed'`（`console.error` 記錄）→ 回傳。
  - `resendReply(ticketId: string) -> Promise<{ ticket_id, mail_status }>`：`BEGIN` → 同上 `FOR UPDATE`（查無 404；`mail_status <> 'failed'` → `TradeError(409, '只有寄送失敗的回覆可以重寄')`）→ **`UPDATE mail_status = NULL`（佔位，表示寄送中）** → `COMMIT` → 寄信 → `sent`／`failed`。
  - `replyMailHtml({ memberName, subject, message, reply }) -> string`：每個欄位經 `textToHtml`。
- Produces（API）：`POST /admin/service/tickets/:ticket_id/reply`（body `{ reply }`）→ 200 `回覆成功`、`dbdata = { ticket_id, status: 1, mail_status }`；`POST /admin/service/tickets/:ticket_id/resend` → 200 `重寄完成`、`dbdata = { ticket_id, mail_status }`。回應一律在寄信完成之後才送出。

- [ ] **Step 1: 寫紅燈測試**（`tests/test_service.py`；會員 `make_user()`、客服 `make_user(role="support")`；會員以 API 送出問題）
  - `test_escape_html_unit`：`node -e` 呼叫 `escapeHtml('<script>&"\'')` → `&lt;script&gt;&amp;&quot;&#39;`；`textToHtml('a\r\nb\rc\nd')` → `a<br>b<br>c<br>d`。
  - `test_reply_saves_and_sends_mail`：200、`mail_status == 'sent'`；DB `status 1`、`reply`、`replied_by == 客服`、`replied_at` 非 NULL、`mail_status 'sent'`；`wait_for_mail(會員 email)` 恰 1 封、`Subject == 'TripEasy 客服回覆：' + subject`。
  - `test_reply_mail_escapes_html_and_keeps_newlines`：問題 `<script>alert(1)</script>\n第二行`、回覆 `<b>粗體</b> & "引號"\r\n第二行` → HTML 含 `&lt;b&gt;粗體&lt;/b&gt; &amp; &quot;引號&quot;<br>第二行` 與 `&lt;script&gt;`，不含 `<b>粗體` 與 `<script>`。
  - `test_reply_goes_to_current_email`：送出後以 DB 改會員 email（`p0-` 新值）→ 回覆 → 信寄到新 email、舊 email 0 封。
  - `test_reply_twice_is_409_one_mail`；`test_reply_unknown_is_404`；`test_reply_validation`（空白、`\u0000`、2001 字 → 400；含 `\n` → 200）。
  - `test_reply_waits_for_other_reply_then_409_no_mail`：holder `SELECT … FROM service_ticket WHERE ticket_id = %s FOR UPDATE` 後 `UPDATE … SET status = 1, reply = 'x', replied_at = now()` 不提交 → 背景回覆 → `blocked_queries` 含 `FROM public."service_ticket" s` 且以 `FOR UPDATE OF s` 結尾 → commit → 409、會員 Mailpit 0 封。
  - `test_concurrent_replies_one_200_one_409_one_mail`：`Barrier(2)` 5 輪（每輪新會員、新 ticket）→ 兩個回應都回來後 `sorted(codes) == [200, 409]`，`wait_for_mail(該會員, 1)` 的長度恰為 1。
  - `test_resend_failed_sends_and_marks_sent`（以 DB 設 `status 1`、`reply`、`mail_status 'failed'` → 200 `重寄完成`、`mail_status 'sent'`、1 封）；`test_resend_not_failed_is_409`（parametrize `mail_status` 為 `sent`、NULL，以及 `status 0` → 409）；`test_resend_unknown_is_404`。
  - **Review Focus 2** `test_concurrent_resend_sends_once`：`Barrier(2)` 5 輪，每輪新會員的 ticket 以 DB 設為 `failed` → `sorted(codes) == [200, 409]`、該會員恰 1 封。
  - `test_reply_mail_failure_marks_failed`（**條件**：Task 0 (g) 的空收件者手法「可行」才寫；不可行則不寫，Task 20 報告列為已知缺口，不以其他手法冒充）：會員 `make_user()` 送出問題後，以 DB `UPDATE "user" SET email = '' WHERE user_id = <會員>`（nodemailer 拒絕空收件者）→ 以 API `POST /admin/service/tickets/<id>/reply` → **HTTP 200**、`dbdata.mail_status == 'failed'`；DB `status 1`、`reply` 已存、`mail_status 'failed'`；Mailpit 寄給原 email 0 封 → 以 DB 還原原 email → API `resend` → 200、`mail_status == 'sent'`、`wait_for_mail(原 email)` 恰 1 封。清理：email 改成空字串期間 `purge_leftover_test_data` 認不出 `p0-` 前綴；為防測試程序中斷留下空 email 的會員（`user_email_lower_key` 會擋下一次的空 email），`tests/conftest.py::purge_leftover_test_data` 另刪除 `email = ''` 的會員（seed 與正常註冊都不會有空 email，`users` 計數一併計入）；所以測試以 `try/finally` 還原 email，且該會員一律由 `make_user` 的 teardown 依 `user_id` 刪除（不依賴 purge）。
  - 矩陣兩列、`test_denied_valid_request_changes_nothing` 的 `service.reply` case；sweep `service.reply` target。
- [ ] **Step 2: 跑紅燈**：`uv run pytest tests/test_service.py tests/test_permission_matrix.py tests/test_validator_sweep.py -v --tb=short`；holder 與兩支 Barrier 測試各跑 5 次。預期紅：回覆與重寄路由不存在（404 或路由 404），所有回覆、重寄、escape（`utils/html.js` 不存在）測試紅、矩陣兩列與涵蓋測試紅。存 `task-16-red.txt`，commit 總覽 `test: 客服回覆與重寄（寄信跳脫、只寄一次、寄送失敗）🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；`docs/lock-order.md` N6（只鎖一列 `service_ticket`；`FOR UPDATE OF s` 不鎖 `user`；回覆 UPDATE `replied_by` 的 FK 檢查對工作人員的 `user` 列取 KEY SHARE（與 §12、例外 1 的清單一致）；寄信在 COMMIT 之後，交易內不做網路 I/O）、N7（同 N6，佔位 UPDATE 後 COMMIT）；`.env.example`。
- [ ] **Step 4: 綠燈與突變**：`uv run pytest tests -q`。突變：拿掉 `status <> 0` 檢查 → `test_reply_twice_is_409_one_mail` 紅；寄信失敗時改為 ROLLBACK（不寫入 `failed`）→ `test_reply_mail_failure_marks_failed` 紅（該測試未寫時省略此項）；拿掉 resend 的佔位 UPDATE → `test_concurrent_resend_sends_once` 紅（多跑幾次直到紅，次數記入 evidence）；`replyMailHtml` 不經 `textToHtml` → escape 測試紅。commit backend `feat: 客服回覆與重寄，COMMIT 後寄信、內容 HTML 跳脫、寄送失敗可重寄 🟢`；總覽 `docs: 上鎖順序新增客服回覆與重寄`。

### Task 17: 會員「聯絡客服」分頁、後台客服回覆頁、完整流程 E2E（雙審）

**Files:**
- Create: `e2e/test_service_flow.py`
- Modify: `frontend/src/views/admin/manage/serviceSetting.vue`（整檔改寫：移除 `HeaderComponent`／`FooterComponent`、寫死 FAQ、`v-html`）、`views/admin/userprofilePage.vue`（`TAB_KEYS.contact` 與表單）、`router/index.js`（`service` meta）、`utils/adminMenu.js`（`service`）、`utils/api.js`（`apiUrl_service = ${baseUrl}/api/${version}/user/service`，`isMemberApi` 納入；新函式）、`e2e/test_admin_access.py:18-23`（GC17：`admin`、`support` 加 `service`）、`e2e/test_admin_access.py:70-89`（GC17：`service` 情境改為「admin 與 support 可開、標題 `客服回覆`；其餘導回儀表板」，移除 `我想問...` 斷言；函式改名 `test_website_and_service_follow_permissions`）

**Interfaces:**
- Consumes：Task 14–16 的 API。
- Produces（`api.js`）：`post_service_ticket({ subject, message })`、`get_admin_tickets({ status, keyword, page = 1, limit = 20 })`、`get_admin_ticket(ticketId)`、`post_ticket_reply(ticketId, reply)`、`post_ticket_resend(ticketId)`。
- Produces（會員分頁）：`?tab=contact`，`contact-form`（`主旨`、`問題內容` textarea、`送出`）；`userStore.isStaff`（與 router 守衛一致；角色未載入時 `permissions` 為 `[]`，不判為工作人員）時側欄不列「聯絡客服」，直接開 `?tab=contact` 也只顯示說明 `工作人員帳號無法送出客服問題`、不顯示表單；成功 Swal 顯示後端訊息並清空表單；429 由 `tradeRequest` 顯示。不顯示歷史。
- Produces（後台頁）：標題 `客服回覆`；`admin-ticket-row` 列表（主旨、會員、狀態 `待回覆`／`已回覆`、建立時間）、狀態篩選、關鍵字、分頁；點列開 `admin-ticket-detail`（會員姓名與 email、主旨、問題內容 `pre-line`；已回覆時顯示回覆內容與 `ticket-mail-status`：`sent` → `已寄出`、`failed` → `寄送失敗，可重寄` 與 `重寄` 按鈕、NULL → `寄送中`）；待回覆時顯示回覆 textarea 與 `送出回覆`。

- [ ] **Step 1: 寫紅燈測試**（`e2e/test_service_flow.py`）：**`test_service_flow(page, browser, make_user)`**（spec §11：會員登入 → `#/admin/userprofile?tab=contact` 送出 `p6b-` 主旨、內容 `<script>x</script>\n第二行` → `support`（新 context）開 `#/admin/manage/service` 找到該列 → 明細看到問題（兩行、文字形式的 `<script>`）→ 回覆 `<b>好的</b>\n第二行` → `ticket-mail-status` 為 `已寄出` → `wait_for_mail(會員 email)` 恰 1 封、HTML 含 `&lt;b&gt;好的&lt;/b&gt;<br>第二行`、不含 `<b>好的`）；`test_mail_failed_shows_resend(page, db, make_user)`（以 DB 把已回覆單設 `failed` → 明細顯示 `寄送失敗，可重寄` → `重寄` → `已寄出`、1 封）；`test_member_contact_form_validation(page, make_user)`（主旨只填空白、內容有值 → 按 `送出` → 回應 400、Swal 含 `請填寫「主旨」`、DB 沒有新客服單；表單不做前端必填攔截，錯誤一律由後端訊息呈現）；`test_product_manager_cannot_open_service(page, make_user)`；`test_staff_does_not_see_contact_tab(page, make_user)`（`support` 開 `#/admin/userprofile?tab=contact` → **先等錨點** `get_by_text('工作人員帳號無法送出客服問題')` 可見（只在角色載入且為工作人員後出現）→ 再斷言側欄 `.sidebaritem` 中沒有 `聯絡客服`、`contact-form` 數量 0）；`test_member_sees_contact_tab(page, make_user)`（一般會員以 `with page.expect_response(lambda r: '/login/status' in r.url) as info:` 包住 `page.goto(<#/admin/userprofile?tab=contact>)`，確認 `info.value.status == 200` → 側欄 `.sidebaritem` 有 `聯絡客服`、點擊後 `contact-form` 可見）。GC17 依 Files。
- [ ] **Step 2: 跑紅燈**：`uv run pytest e2e/test_service_flow.py e2e/test_admin_access.py -v --tb=short`。預期紅：會員中心沒有「聯絡客服」、客服頁仍是舊的寫死 FAQ 頁、改過的 `MENU_BY_ROLE` 與 service 情境。存 `task-17-red.txt`，commit 總覽 `test: 會員聯絡客服、後台回覆、寄信 E2E 🔴`。
- [ ] **Step 3: 實作**：依 Interfaces；eslint 0 error；`grep -rn "v-html" frontend/src` 與 Task 0 (f) 相比，`serviceSetting.vue` 已不在清單、沒有新增。
- [ ] **Step 4: 綠燈與突變**：`scripts/ci.sh` 全綠。突變：問題內容改用 `v-html` → `test_service_flow` 紅。commit frontend `feat: 會員聯絡客服分頁、後台客服回覆頁（含重寄）🟢`。

## 收尾

順序（主對話決定）：整分支審查與其修正 → 乾淨環境全量 CI → 報告定稿與手動走查紀錄。乾淨環境之後不再預期改程式。

### Task 18: 整分支 final review 與修正、上鎖順序與契約核對、報告初稿、README（雙審）

**Files:**
- Create: `docs/reports/phase-6b.md`
- Modify: `docs/lock-order.md`、`docs/db-contract.md`、`README.md`；審查要求修正時的程式與測試

- [ ] **Step 1: final whole-branch review**：reviewer-opus＋reviewer-fable 平行、互不看結果，審三個 repo 的 `phase-6b`（相對 `main`／`dev` 的全部差異）；主對話比對後交使用者裁決。Critical／Important 退回 implementer，依 GC3 紅綠修正（每項修正至少一次 GC23 突變）、修完複審；修正後跑受影響的測試與 `uv run pytest tests -q`、`uv run pytest e2e -q`（GC22）。
- [ ] **Step 2: 上鎖順序核對**：頂端核對基準改為 backend `phase-6b` HEAD（Step 1 修正之後）；本階段新增或改寫的表格列（§15 清單第 5、10–13 列、N1–N8）、§12 與例外 1 的 `user` 清單、「檢查結果」第 9 點的補註逐條 `sed -n` 核對 `file:line`；「對應的測試」加入本階段所有併發測試名。其餘 P6a 段落的行號，以 `git -C backend diff fcf2ef5 HEAD -- src` 判斷有變動的檔案才重核，未變動者註明沿用。
- [ ] **Step 3: 契約收尾**：V9–V12 四節在、`tour_base` 節的註記已更新（GC15）。
- [ ] **Step 4: 報告初稿** `docs/reports/phase-6b.md`，**骨架沿用 `docs/reports/phase-6a.md`**：標頭（日期、三個 repo 起點與分支最後 commit；合併、tag、CI run 留「待主對話合併後補」）；§0 摘要表（測試數 1667 → 「待 Task 19 填入」、migration V9–V12、後端、前端、審查（含 Step 1 結論）、已知限制）；§1 每個問題：現象 → 根因與行號（`phase-6a` tag 的行號）→ 紅燈 evidence → 修正 → 綠燈 → 突變 evidence（促銷互蓋與 23503、異動 PATCH 必 400 與互蓋、優惠券 PATCH／DELETE 500 與金額漂移、控制字元 500、B.2 #1／#11／#17／#18／#22／#26、逾時篩選）；§1「必須修改的既有測試」（GC17 全部條目）；§1「計畫階段決定事項」與主對話裁決（見本計畫末節與 spec §14）；§1 promo_price 取整與 seed 一致化的結論（spec §3.1）；§1 `DELETE /promotions` 對不存在行程的回應（沿用 404）；§1 B.2 #11 的觸發手法（臨時 FK 表）與「多列死鎖：V9 加預鎖後結構上消除，仍為推定」；§1 寄信失敗的測試手法（空收件者）或已知缺口；§2 權限矩陣結果表（待 Task 19 的 `matrix.xml`）；§3 測試分層與數量（待 Task 19）；§4 操作指南（新頁面的路徑、各角色看得到的選單）與「手動走查紀錄」（待 Task 20）；附錄 A 變更檔案；附錄 B 已知限制（spec §1.2 的不做項目、P6a spec §13 第 11 點維持、B.2 中 P6b 未處理的編號、寄信途中程序中斷時 `mail_status` 停在 NULL 無法重寄（首次回覆與重寄皆然）、促銷期間 8 小時差（沿用 `docs/reports/phase-1.md:326` 使用者 2026-11-01 維持現狀的裁決）、`middlewares/admin/index.js:36,120,407` 未動、N8 改期限的 `ORDER BY coupon_id` 與 D23 指派的 `user_ids` 排序沒有決定性測試）。**⛔ 停下請使用者審閱初稿。**
- [ ] **Step 5: README**：版本對照表加 `| P6b 後台補齊 | phase-6b | phase-6b | [phase-6b.md](docs/reports/phase-6b.md) |`；`refs.env` 維持 `phase-6b`。
- [ ] **Step 6: Commit**（總覽；程式修正已在 Step 1 依 GC3 各自 commit）：`docs: P6b 報告初稿、上鎖順序核對、契約收尾、README 版本對照`。

### Task 19: 乾淨環境全量 CI（單審；非 TDD）

**Files:**
- Create: `docs/reports/evidence/phase-6b/task-19-clean-ci.txt`、`docs/reports/evidence/phase-6b/matrix.xml`

- [ ] **Step 1**：⛔ 停下，請使用者自己執行 `! docker compose down -v`，確認後再繼續。
- [ ] **Step 2**：`scripts/ci.sh` 連跑兩次（第 2 次保留 volume；GC22），每次記錄 passed／xfailed／skipped、pytest 報告的耗時、exit code；原始摘要（GC3 的 `sed`）存 evidence。任何一次不是全綠 ⛔ 停下回報，不得重跑到綠為止；若需要改程式，修正後是否再 `down -v` 由使用者決定。
- [ ] **Step 3**：`uv run pytest tests/test_permission_matrix.py -q --junitxml=docs/reports/evidence/phase-6b/matrix.xml`。
- [ ] **Step 4: Commit**（總覽）：`docs: P6b 乾淨環境連跑兩次結果與矩陣 junit`。

### Task 20: 報告定稿與手動走查紀錄（單審；非 TDD）

**Files:**
- Modify: `docs/reports/phase-6b.md`

- [ ] **Step 1: 填入數字**：§0 測試數與耗時、§3 測試數量與 CI 結果（皆抄 Task 19 evidence）；§2 權限矩陣結果表（41 支 × 5 角色＋401 欄，以不 commit 的 `uv run python -` 讀 `matrix.xml` 產生，指令寫在報告）。
- [ ] **Step 2: 手動走查**（P6a spec §10「P6a、P6b 全部結束後一次手動跑完整一輪」）：⛔ 請使用者依下列清單在瀏覽器操作並口述結果，agent 記錄到報告 §4「手動走查紀錄」（每項：操作、結果、日期）。**一律用新註冊的帳號、`p6b-` 開頭的 FAQ 分類、`p3-` 開頭的行程、`P4` 開頭的券；不得改任何 seed 帳號的角色或資料，不得動 V11 的 7 筆初始 FAQ 的內容或順序（GC9）。** 準備：使用者在前台註冊 5 個帳號，email 依序 `p0-walk-admin@example.com`、`p0-walk-pm@example.com`、`p0-walk-mkt@example.com`、`p0-walk-sup@example.com`、`p0-walk-member@example.com`；agent 以 `docker compose exec -T postgres psql` 把前四個的 `role` 依序設為 `admin`、`product_manager`、`marketing`、`support`（只改這四個新帳號，指令與輸出記入報告）。另由 pm 先在後台新增兩個走查行程（標題 `p3-走查-上架`：travel、上架、含完整明細與未來出發日，供第 (5) 項結帳；`p3-走查-下架`：建立後下架），**第 (3)–(5) 項只對這兩個行程操作，不得對任何 seed 行程建促銷或異動**。清單：(1) 五個走查帳號各登入一次，選單符合 §4 的表、member 的會員中心有「聯絡客服」、工作人員沒有；(2) pm 新增（`p3-` 標題）、編輯、下架、刪除一個行程；(3) mkt 對 `p3-走查-上架` 與 `p3-走查-下架` 建促銷（下架行程也出現在挑選清單）、建 `P4` 券並指派給 member；(4) pm 對 `p3-走查-上架` 新增多行異動通知，前台行程頁看得到；(5) member 把 `p3-走查-上架` 加入購物車、結帳套用該券並付款；sup 在後台訂單看到並退款；(6) member 送出聯絡客服，sup 回覆，Mailpit（`http://localhost:8025`）收到信；(7) sup 在 `p6b-走查` 分類新增兩筆 FAQ 並下移其一，前台 `/faq` 與頁尾連結正確，初始 7 筆不動；(8) walk-admin 把 walk-sup 改成 product_manager，walk-sup 在原頁按任一寫入鈕後選單即時更新。走查資料下次測試的 purge 會清除（`p0-`、`p3-`、`P4`、`p6b-` 前綴）。走查若發現必須改程式：⛔ 停下回報，修正依 GC3，修正後是否再 `down -v` 與重跑 Task 19 由使用者決定。
- [ ] **Step 3: Commit**（總覽）：`docs: P6b 報告定稿、手動走查紀錄`。合併、tag、push 不在本計畫內（GC2）。

---

## Self-Review（起草時自查）

- **Spec 覆蓋**：§1.1 第 1 點 → Task 1–3、5–9；第 2 點 → Task 12、13；第 3 點 → Task 14–17；第 4 點 → Task 2、3（B.2 #1、#26）、4（#11）、5（#18）、13（#17 前半）、17（#17 後半）、10（#22）、11（§13 #12）。§1.2 不做：Task 18 報告附錄 B。§1.3 反目標：GC27、Task 2／3 互蓋與 `tour_base` 斷言、GC26（v-html）、Task 16（一次寄信、COMMIT 後寄）、Task 6（金額規則）、GC25。§3.1 → Task 1、2；§3.2 → Task 2；§3.3 → Task 3；§3.4 → Task 2、3（lock-order 表格）。§4.1 → Task 5；§4.2 → Task 5、6；§4.3 → Task 6；§4.4 → Task 9。§5 → Task 7、8。§6 → Task 12、13。§7.1–7.3 → Task 14、15、17；§7.4 → Task 16；§7.5 → Task 16（`.env.example`）。§8.1 → Task 3（`MULTILINE_TEXT`）與各 validator；§8.2 → GC25；§8.3 → Task 7–9、13、17（`tradeRequest`）、Task 10、17（`isMemberApi`）。§9 → 見上。§10 → Task 12（`faq:write`）、14–16（`service:reply`）、權限矩陣節。§11 → 各 Task 測試、Task 15（Mailpit helper）、16（並行、寄信失敗）；§12 → Task 18（整分支審查、報告初稿）、19（乾淨環境）、20（報告定稿、手動走查）。§13 留給實作者的六項：promo_price 取整（本計畫定在 SQL，Task 2）、`DELETE /promotions`（沿用 404）、版面與元件（實作者）、代碼大小寫（固定大寫、不忽略大小寫）、寄信失敗手法（空收件者走真 API；Task 0 (g) 探測＋Task 16 條件）、migration 切分（GC24，一 Task 一支）。
- **Step scan**（起草後修正）：Task 2 的 `create_date` 補 `.optional()`（`strictDate` 預設必填，矩陣探測不帶它會 400）；Task 4 的 `_assert_no_open_tx` 補參數（簽名為 `(tour_ids)`）；Task 5 的解除綁定訊息原本寫「擇一」，改為釘死 `「優惠券」編號格式不正確`，並在共用約定逐一對應欄位；Task 7 的會員端價格斷言改指 `GET /user/product/search/:tour_id` 的 `promotion.promo_price`，期間改「台北昨天～明天」；Task 9 `test_batch_expiry` 補斷言；Task 13 的突變改為指名會紅的測試；Task 17 的表單驗證測試改為只走後端 400；Task 8、9、11–14、16、17 的紅燈步驟補「預期紅／回歸測試」；Task 12、14 把 `conftest.py` 的 purge、`delete_user`、`FINGERPRINT_TABLES` 改動移到綠燈步驟（表不存在時會讓整輪測試出錯）；Task 1、5 的 migration 突變改為暫改檔案後還原（測試直接讀檔執行）。
- **型別一致**：`MULTILINE_TEXT`、`replyTicket(ticketId, operatorId, reply)`、`resendReply(ticketId)`、`escapeHtml`／`textToHtml`、`wait_for_mail(address, count, timeout)`、`mailpit_messages`、`mail_html`、`make_faq`、前端各 `api.js` 函式名在 Interfaces 與測試引用處一致；矩陣 id 與「權限矩陣」節一致；migration 版號 V9–V12 與 `test_flyway_applied_v1_to_v9`～`v12` 依 Task 順序遞增。
- **Review Focus**：五項都對到擁有該程式的 Task 與測試名（Task 6、16、2、11、12；前端另有 Task 9）。另外檢查過、已有測試涵蓋而未列入的輸入類別：keyword 含 `%`／`_`（Task 2 `test_tours_keyword_percent_is_literal`）、翻頁超過最後一頁（Task 2、5、15）、控制字元（Task 2、3、5、12、14、16）、行程在寫入期間被刪（Task 2、3 的 holder 測試）、會員改 email 後回覆（Task 16）。
- **Proportion**：本計畫約 630 行，spec 約 260 行，約 2.5 倍（P6a 計畫 570 行對其 spec 約 390 行）。偏長的原因是「共用約定 · 訊息」逐字列出約 80 條訊息、§15 表格列與每支併發測試的 holder 腳本描述；這些都是實作者無法自行決定、且測試要逐字斷言的值。全文沒有函式本體，程式碼只出現在 SQL 片段、DDL 與 regex 等規格本身。
- **審查後修訂（2026-12-04）**：依主對話審查結果修訂——多列死鎖改為「結構上消除、仍為推定」（GC13、Task 3、4、D2）；寄信失敗改走真 API 的空收件者手法（Task 0 (g)、Task 16、D20）；手動走查只用新帳號與前綴資料（Task 20）；整分支審查移到乾淨環境之前，收尾由 Task 18、19 兩個變成 Task 18、19、20 三個（D22）；另採納建議：聯絡客服分頁對工作人員隱藏（D21）、指派去重排序（D23）、改期限預鎖（D24）、`user` 鎖清單補 `replied_by` 與 FK KEY SHARE、purge 清臨時 FK 表、Task 11 補 E2E、去掉所有「或實作寫法」並以 GC13 固定 `public."<表名>"` 寫法、`make_coupon` 碰撞測試只換 conftest 參照、Task 8 斷言具體化、GC24 預檢只限 V9／V10。
- **沒把握的地方**：Task 0 (g) 空收件者寄信失敗與 Mailpit 立即可查的探測；`blocked_queries` 的語句字串比對依實作的 SQL 寫法（測試以實作後的語句為準，但必須含表名與鎖子句）；`e2e/test_admin_orders.py` 的 `共 19 筆` 是否受逾時判斷影響（Task 11 實測）。

## 計畫階段決定事項與裁決（2026-12-04；A 類已寫入 spec §14）

### A. 與 spec 文字不同，或改了既有 API 契約（已裁決，寫入 spec §14）

主對話裁決（2026-12-04）：D1、D6、D14、D17、D18、M2、M6 照計畫；D2、D3、D13、D22 見各列「裁決」。

| # | 決定 | 理由 |
|---|---|---|
| D1 | 促銷 GET（spec 寫「現況保留」）與異動 GET 改為 `{ data, total }`（列表 SQL 形狀），不維持陣列 | 新頁面需要總數分頁（P6a 頁面慣例）；兩支 API 從未有前端使用；`tests/test_api_smoke.py::data_rows`（`:38`）兩種形狀都接受、`assert_has_keys`（`:33`）是子集合比對，多出的 `discount_percent`／`異動通知內容` 不影響，不需改既有測試。若裁決維持陣列：Task 2、3 的 GET 只加欄位，前端以「回傳筆數 < limit」判斷最後一頁 |
| D3 | 促銷期間改為只收 `YYYY-MM-DD`（原為 `Joi.date().iso()`），結束日寫成 `23:59:59` | 與 seed 一致；`timestamp` 欄位收到帶時區的 ISO 字串會被靜默丟掉時區。**已知限制**：`tour_base` 以 DB 的 `now()`（UTC）比對 `timestamp`，以台北時間看，促銷會晚 8 小時開始與結束。**裁決**：維持，沿用 `docs/reports/phase-1.md:326`（使用者 2026-11-01 對促銷時區偏移選擇維持現狀），報告附錄 B 記錄 |
| D6 | 優惠券改金額除了 spec 寫的 `user_coupon` 列鎖，另先對 `coupon` 列取 `FOR UPDATE` | 擋住「改金額期間新指派並立即套用」：指派 INSERT 對 `coupon` 取 KEY SHARE，會被擋到改金額提交後；只鎖 `user_coupon` 看不到這期間新增的列 |
| D14 | FAQ 重排只限單一分類（`category` 必填），spec 寫「同一分類（或全部）」 | 前台依分類分組，全部重排沒有使用情境；單一分類的鎖範圍較小 |
| D17 | 異動 GET 的 `create_date` 不再生效（未知參數忽略） | 原本以 timestamp 等值比對幾乎查不到，且未經驗證直接進 SQL（壞日期回 500）；前端不用 |
| D18 | 訂單篩選 `payment_status` 新增 `pending`／`overdue` 兩個值，數字值語意不變（spec 未指定參數形狀） | 不破壞既有呼叫；前端改送新值；`e2e/test_admin_orders.py:325-326` 列 GC17 |
| D13 | `service_ticket.replied_at` 維持 spec 的 `TIMESTAMP` | **裁決**：維持（全 schema 一致），不改 `TIMESTAMPTZ` |
| D2 | 所有 notification 寫入（含 PATCH／DELETE）都先依 `tour_id` 取 `tour` 的 `FOR KEY SHARE`；P6a lock-order「檢查結果」第 9 點的多列互等因此**在結構上消除，仍為推定**（未以 GC21 測試證明），第 9 點只補註、不改為已解決 | spec §3.4「依 tour_id 排序鎖定」與 §9 B.2 #11「多列死鎖仍為推定」；**裁決**：維持 spec 路線 |
| D21 | 會員中心「聯絡客服」分頁在 `userStore.isStaff`（與 router 守衛一致；角色未載入時不判為工作人員）時隱藏，直接開網址只顯示說明 | 工作人員送出必 403（D10），不該看到可送出的表單；Task 17 `test_staff_does_not_see_contact_tab` |
| D22 | 整分支 final review 與修正（Task 18）移到乾淨環境 CI（Task 19）之前；之後只剩報告定稿與走查紀錄（Task 20） | **主對話決定**：避免 P6a 那樣 review 後又要再 `down -v` |

### B. spec 沒寫，由計畫決定

| # | 決定 | 理由 |
|---|---|---|
| D4 | promo_price 在 SQL 以 numeric `round` 計算（.5 進位） | 避免 JS／PG 在 .5 的差異；seed 7 筆皆整除，結果一致（spec §13 交給實作者，計畫先釘死） |
| D5 | 已綁定券：只有金額**與現值不同**時才擋；代碼、說明、到期日一律可改 | 表單會送出未改的欄位；代碼不影響已套用訂單的金額 |
| D7 | 指派移除 `ON CONFLICT DO NOTHING`，唯一衝突回 409 `部分會員已綁定此優惠券` | spec §4.2「唯一約束衝突轉 409」的具體做法 |
| D8 | 優惠券列表的搜尋沿用 `coupon` 精確比對 | 代碼固定 6 碼；不擴充 API |
| D9 | 文字上限：FAQ 答案 2000、客服內容與回覆 2000、券說明 500（spec 沒給 TEXT 上限）；異動 1000 為 spec；FAQ 分類 50、問題 200、主旨 100 為欄位長度 | 防灌資料 |
| D10 | 客服單只限 `authRole('User')`，工作人員送出 403 | spec §7.2「只開放已登入會員」 |
| D11 | 待回覆上限：已有 5 筆時第 6 筆 429；以鎖會員 `user` 列 `FOR NO KEY UPDATE` 擋並行超量 | spec「超過 5 筆」；不鎖的話並行可超量 |
| D12 | 重寄以「交易內把 `mail_status` 設 NULL 佔位、COMMIT 後寄」防重複。**已知限制（裁決：寫進報告附錄 B）**：程序在寄信途中中斷時 `mail_status` 停在 NULL、無法重寄，首次回覆與重寄皆然 | CHECK 只允許 `sent`／`failed`／NULL；與回覆的「COMMIT 後寄」一致 |
| D15 | FAQ 初始資料去掉 `Q : `／`A : ` 前綴；「行程安排相關」兩題依答案改寫題目 | 前綴是畫面裝飾；兩題原題目與答案不符 |
| D16 | 非 `tour` 的新鎖路徑（優惠券、FAQ、客服）放在 §15 末尾的獨立表，不混入「`tour` 取鎖路徑清單」 | 主對話指定寫在 §15；該清單的欄位是「取得 `tour` 之後」，不適用 |
| D19 | `DELETE /promotions` 對不存在的行程沿用 404 `查無旅遊項目：…`；行程存在但沒有促銷沿用 200 `刪除失敗` | spec §13 交給實作者「依現有契約」 |
| D20 | 寄信失敗的測試手法：走真正的 `POST …/reply` API，回覆前以 DB 把測試會員 email 設為空字串（nodemailer 回 `No recipients defined`），之後還原 email 再 `resend`；Task 0 (g) 探測不可行則列已知缺口，不以 `node -e` 呼叫內部函式冒充 | spec §11、§13 交給實作者；不停 Mailpit、不改 `.env` |
| D23 | 指派：`user_ids` 加 `.unique()`（400 `會員清單不可重複`），controller 排序後 INSERT | 多列 INSERT 的 FK KEY SHARE 依固定順序取，寫進 N3 |
| D24 | 批次改期限也先 `ORDER BY coupon_id FOR UPDATE` 預鎖（N8） | 與 PATCH、DELETE 同序鎖 `coupon`，筆數不足回 404 |

## spec 與程式碼對不上的地方

| # | spec | 程式碼現況 | 計畫的處理 |
|---|---|---|---|
| M1 | §7.5「`backend/.env.example` 缺 `MAIL_DRIVER`」 | 總覽根目錄的 `.env.example:47-53` 已有 `MAIL_DRIVER=smtp` 等；`scripts/ci.sh` 用的是根目錄那份；`backend/.env.example` 確實沒有 | 照 spec 補 `backend/.env.example`（Task 16），報告註明根目錄已有 |
| M2 | §3.3 PATCH「修驗證 key 不一致」 | 另有：POST 對「已有促銷」也回 400（訊息 `已存在異動通知`），且所有驗證錯誤都是 `欄位未填寫正確` | Task 3 一併修；409 取代 400 |
| M3 | §3.2 `DELETE` 只刪促銷 | 現況 DELETE 連異動一起刪（`controllers/promotion.js:145`），upsert 的 UPDATE 會把異動列改成促銷（`:113-116`） | Task 2 修，互蓋測試涵蓋 |
| M4 | §4.2 `PATCH` 只更新有送的欄位 | 現況未送的欄位寫成 NULL，撞 NOT NULL 回 500；middleware 的重複檢查不排除自己 | Task 6 |
| M5 | §9 B.2 #18「綁定券列表、解除綁定」 | 位置為 `middlewares/admin/index.js:311`（`get_userCoupon`）、`:342`（`delete_userCoupon`），訊息來自 `coupon_Validator.js` 的 `「user_id」`、`「coupon_id」` | Task 5 |
| M6 | §6.1 現有 7 條「兩組題目重複」 | 是「行程安排相關」兩題與「交通與接送」兩題同題不同答，且前者的題目與答案不符 | D15 |
