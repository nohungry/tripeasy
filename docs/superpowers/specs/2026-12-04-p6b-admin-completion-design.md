# P6b 後台補齊 設計

- 日期：2026-12-04
- 狀態：已核准（2026-12-04）
- 前一階段：P6a（tag `phase-6a`，報告 `docs/reports/phase-6a.md`）
- 分支 / tag：`phase-6b`（overview、backend、frontend 三個 repo 同名）
- 報告：`docs/reports/phase-6b.md`

## 0. 目的與為什麼

P6a 完成後台核心（權限、會員、訂單、商品）。後台還有五個區塊是「API 壞掉沒有頁面」或「只有佔位」：促銷、優惠券、異動通知、客服、網站管理，前台的 FAQ 也被隱藏。P6b 把這些補齊，讓後台在作品集展示時沒有死角，也讓每一塊都有 API 與 E2E 測試佐證。

使用者在三個情境（A 後台補齊、B 排程與通知、C 會員權益）中選了 A。B、C 不在本階段。

## 1. 範圍

### 1.1 要做

1. **修促銷、優惠券、異動通知三區塊後端**（§3–§5），並各做一個後台頁。
2. **網站管理 = FAQ 內容管理**（使用者選定）：後台 CRUD + 排序 + 顯示開關；前台新增公開 FAQ 頁；頁尾「常見問題」連結恢復並指向它（§6）。
3. **客服回覆**（使用者選定方案 B）：會員送出聯絡表單 → 後台列表與回覆 → 回覆時寄一封信到 Mailpit（§7）。
4. **收進的既有待辦**（§9）：phase-6a.md B.2 #1、#11（23503 測試部分）、#17、#18（優惠券相關訊息）、#22、#26；B.1 / P6a spec §13 第 12 點（訂單「已逾時」篩選改衍生狀態）。

### 1.2 不做

- 排程（自動下架、逾時結轉）、站內通知、偏好通知寄送——情境 B。
- 等級升級、回饋比例輸出、中英國家對照——情境 C / 其他。
- P6a spec §13 第 11 點（已退款券訂單後台詳情 coupon 為 null）：維持「之後處理」，P6b 不動，測試 `test_admin_order_detail_refunded_coupon_is_null_known_gap` 保留。
- 會員端查看客服回覆的頁面（使用者選 B 而非 C）；訪客送出聯絡表單。
- FAQ / 客服內容的富文字（HTML、Markdown、連結）。
- 優惠券改為訂單快照計價（見 §4.3，僅以規則擋住）。
- B.2 其餘商品、會員、通用項目（#2–#10、#12–#16、#19–#21、#23–#25）。

### 1.3 反目標（技術上能動但算失敗）

- 修促銷或異動時，**讓會員端（首頁促銷、行程詳情、購物車、結帳、收藏、訂單）看到的促銷價或異動內容改變**——除非是後台刻意修改的結果。`tour_base` 視圖的輸出欄位與語意不變。
- 任何新文字欄位用 `v-html` 呈現。
- 回覆一次寄出兩封信，或信寄出但資料庫沒記錄回覆。
- 後台改券額後，已套用或已付款訂單的應付金額跟著漂移。
- 新端點回 500 作為可預期的錯誤（23503、22021、唯一衝突都要轉 4xx）。

## 2. 做法（Approaches）

| 做法 | 內容 | 取捨 |
|---|---|---|
| 1. 一個 P6b，先修後建 | 一條 `phase-6b` 分支：先修三舊區塊後端 + 測試 + 頁面，再做 FAQ，最後客服回覆與寄信，結束打一個 tag | 與 P6a 同節奏；分支長、無中間 tag |
| 2. 拆 P6b / P6c | 修復三區塊為 P6b，FAQ + 客服為 P6c，各自 tag 與報告 | 每段短、多一個里程碑；多一輪合併/CI/報告流程 |
| 3. 依功能逐一完成 | 一個區塊做完前後端再做下一個 | 共用修正（notification 表、控制字元）分散，易重複或不一致 |

**使用者選做法 1**（主對話原本推薦 2）。計畫內仍依「舊三區塊 → FAQ → 客服」排序，讓前半段先穩定。

## 3. 促銷與異動通知（共用 `notification` 表）

### 3.1 資料（主對話判斷：不拆表）

促銷與異動繼續共用 `notification`，以 `type` 區分，所有讀寫都要帶 type 條件。新 migration（V9 起）：

1. 預檢：若存在同 `(tour_id, type)` 多筆或 type 不在 `('促銷','異動')`，migration 以 `RAISE EXCEPTION` 中止並說明（目前 seed 無此情況）。
2. `CHECK (type IN ('促銷','異動'))`。
3. `UNIQUE (tour_id, type)`（同時提供 tour_id 索引）。

既有測試 `tests/test_views_a.py:248-262`（`test_tour_base_latest_notification_of_same_type_wins`）、`tests/test_views_c.py:70-76`、`:146-147` 刻意對同一行程插入多筆同類型通知，加約束後必須依 GC17 改寫或刪除（列出原因）。`tour_base` 的「同類取最新」邏輯從此不會觸發，視圖不改。

**折扣語意統一（主對話判斷）**：`notification.discount` 定義為「折扣百分比」（10 = 打 9 折，與 seed 現值一致），`promo_price = round(price × (100 − discount) / 100)`。API 欄位由 `discount_rate`（0<x<1）改為 `discount_percent`（整數 1–99）。此 API 從未有前端使用，改契約不影響會員端；seed 不需改，但 promo_price 計算與 seed 現值的取整方式由實作者核對 `db/seed-build/` 後統一，並列入報告。

### 3.2 促銷 API（`/api/v1/admin/promotions`）

| 端點 | 權限 | 行為 |
|---|---|---|
| `GET /` | promotion:read | 現況保留（只列有促銷紀錄的行程）；**新增輸出 `discount_percent`**；keyword/country/region 加控制字元檢查（B.2 #26） |
| `GET /tours`（新） | promotion:read | 列出全部行程（含下架）供挑選：編號、名稱、上下架、價錢、目前促銷（期間、折扣）、分頁與 keyword。解決 marketing 沒有 `product:read` 無法挑行程的問題（P6a spec :83），不另加 product:read |
| `POST /upsert` | promotion:write | 只動 `type='促銷'` 列：`INSERT … ON CONFLICT (tour_id,type) DO UPDATE`；整批在交易內；tour 不存在回 404（取代 23503→500，B.2 #1） |
| `DELETE /` | promotion:write | 只刪 `type='促銷'`；不存在的 tour_id 的處理與現況一致或回 404，由實作者依現有契約決定並寫入報告 |

### 3.3 異動通知 API（`/api/v1/admin/change-info`）

| 端點 | 權限 | 行為 |
|---|---|---|
| `GET` | changeinfo:read | 仍列全部行程（PM 挑選用），**新增輸出 `異動通知內容`**，並新增篩選 `has_change`（true/false）；keyword/country/region 控制字元檢查（B.2 #26） |
| `POST` | changeinfo:write | 只檢查同行程是否已有 `type='異動'`（已有促銷不再擋）；已有 → 409；交易內；tour 不存在 404 |
| `PATCH` | changeinfo:write | 修驗證 key 不一致（必 400 的 bug）；只更新 `type='異動'`；不存在 → 404 |
| `DELETE` | changeinfo:write | 只刪 `type='異動'` |

`message` / `change_desc` 套用「多行文字規則」（§8.1），長度 1–1000。

### 3.4 鎖

所有寫 `notification` 的路徑在交易內依 `tour_id` 排序鎖定，必須與 `docs/lock-order.md` §15 的 tour 鎖路徑相容（刪商品 FOR UPDATE、結帳 FOR KEY SHARE 預鎖）。新增或修改的鎖路徑以**表格列**加入 §15，不寫概括句。B.2 #11 的處理見 §9。

## 4. 優惠券

### 4.1 資料

新 migration：預檢 `coupon.code` 重複（有則中止並列出），加 `UNIQUE (code)`。

**代碼格式統一（主對話判斷）**：結帳折扣只接受 `^[A-Z0-9]{6}$`（`discounts_Validatior.js:11-12`），但後台新增/修改不檢查，可能建出永遠無法套用的券。後台 `POST /`、`PATCH /update/:id` 的 `coupon` 欄位改為同一規則（400）。因格式固定大寫，唯一比對不需忽略大小寫。migration 預檢若發現既有不合格式的代碼只列出不中止（seed 現值皆合格）。

`tests/conftest.py` 的 `make_coupon` 維持 6 碼（`P4` + 4 hex），改為遇唯一衝突重試（GC17：列出改動與原因）。

### 4.2 API 修正（`/api/v1/admin/coupons`）

- `PATCH /update/:id`：只更新有送的欄位；代碼重複檢查排除自己；唯一衝突 → 409。
- `DELETE /`：交易內；任一券仍有 `user_coupon` 列 → 409（訊息建議改用「改期限」讓它失效），整批不刪。
- `GET /`：允許 `page`、`limit`（目前送了會 400），回傳分頁格式與其他後台列表一致。
- `POST /`、`/assign`：唯一約束衝突轉 409（防 race）。
- B.2 #18：優惠券相關中介層的 Joi 訊息改走 `userMessage`（不含參數名），範圍見 §9。

### 4.3 已綁定券的修改規則（使用者已裁決）

背景：`computePayable` 即時讀 `coupon.discount`，只有已退款訂單用付款快照。PATCH 修好後，若改了被套用中（`user_coupon.status=-1`）或已付款（`status=1`）的券額，訂單應付金額會漂移，未付款訂單甚至會因 notify 金額不符而無法結為已付款。

使用者選定規則：**券若有任何 `status IN (-1, 1)` 的 user_coupon，`discount_amount` 不可改 → 409**；`description` 與 `end_date` 一律可改；只綁定未使用（status=0）的券可改金額（之後套用時才讀，不會漂移）。

**鎖（主對話判斷，依 builder check 修正）**：結帳 `reserveDiscount` 只對 `user_coupon` 下 FOR UPDATE（`trade.js:303`），從不鎖 `coupon`，所以鎖 `coupon` 擋不住。PATCH 改金額時，在交易內依 `user_coupon_id` 排序對該券全部 `user_coupon` 列 FOR UPDATE，再檢查 status、再更新；`trade.js` 不改。新路徑以表格列加入 `docs/lock-order.md`。

**逾時未付款訂單**：P6b 不做結轉排程，被棄置的逾時訂單會讓券停在 -1。使用者選定：接受現況，409 訊息提示「請先取消使用此券的未付款訂單」，PATCH 不自行結轉（避免 PATCH 鎖 orders 改變上鎖順序）。

### 4.4 後台頁

列表（分頁、代碼搜尋）、新增、編輯、批次改期限、刪除、指派給會員（以既有會員列表 API 搜尋挑選，marketing 有 member:read）。無 `coupon:write` 時隱藏寫入按鈕。

## 5. 三區塊的後台頁（促銷、異動通知）

- **促銷管理**（promotion:read）：促銷列表；新增/編輯以 `GET /tours` 挑選一或多個行程，填折扣百分比與期間；刪除。
- **異動通知**（changeinfo:read）：行程列表含異動內容欄與 `has_change` 篩選；新增、編輯（textarea，純文字保留換行）、刪除。
- 側欄 `adminMenu.js` 新增對應項目與權限條件；路由 meta 用 `permission`。

## 6. FAQ 內容管理（網站管理）

### 6.1 資料

新表 `faq`：`faq_id uuid PK`、`category VARCHAR(50) NOT NULL`、`question VARCHAR(200) NOT NULL`、`answer TEXT NOT NULL`、`sort_order INT NOT NULL`、`is_published BOOLEAN NOT NULL DEFAULT true`、`created_at`、`updated_at`（沿用 V2 的 updated_at trigger 慣例）。

初始資料：把 `serviceSetting.vue` 現有 7 條（4 類）放進**版本化 migration**（不放 `R__seed`，避免 seed 變更重跑時覆蓋後台編輯）。現有兩組題目重複、答案不同（:114/:118、:115/:119），改寫題目使其可區分（主對話判斷），不刪內容。「提出問題」分類不搬（它是表單，由客服功能取代）。

### 6.2 API

| 端點 | 權限 | 行為 |
|---|---|---|
| `GET /api/v1/faq`（公開） | 無 | 只回 `is_published=true`，依 category、sort_order 排序 |
| `GET /api/v1/admin/faq` | faq:write | 全部（含未發佈） |
| `POST /api/v1/admin/faq` | faq:write | 新增 |
| `PATCH /api/v1/admin/faq/:id` | faq:write | 部分更新 |
| `DELETE /api/v1/admin/faq/:id` | faq:write | 刪除 |
| `PATCH /api/v1/admin/faq/order` | faq:write | 傳 id 陣列重排同一分類（或全部）的 sort_order，交易內 |

### 6.3 頁面

- 後台「網站管理」頁（取代佔位 `websiteSetting.vue`）：列表、新增、編輯、刪除、上移下移、發佈開關。
- 前台 FAQ 頁（公開路由，例如 `/faq`）：依分類分組、純文字保留換行（`white-space: pre-line`），不用 v-html。
- `FooterComponent.vue`「常見問題」恢復並指向 `/faq`（B.2 #17 前半）。

## 7. 客服回覆

### 7.1 資料

新表 `service_ticket`：`ticket_id uuid PK`、`user_id uuid NOT NULL FK user`、`subject VARCHAR(100) NOT NULL`、`message TEXT NOT NULL`、`status SMALLINT NOT NULL`（0 待回覆、1 已回覆，CHECK）、`reply TEXT NULL`、`replied_by uuid NULL FK user`、`replied_at TIMESTAMP NULL`、`mail_status VARCHAR(10) NULL`（`sent` / `failed`，CHECK）、`created_at`。

### 7.2 會員端

- 只開放已登入會員（主對話判斷，使用者未反對）。
- 會員中心 `userprofilePage.vue` 新增分頁「聯絡客服」：主旨 + 內容表單，送出後顯示成功訊息。不顯示歷史與回覆（方案 B）。
- `POST /api/v1/user/service/tickets`：需登入；同一會員「待回覆」超過 5 筆 → 429（主對話判斷，防灌資料）。

### 7.3 後台

- 權限沿用 P6a 已核准的角色表：`service:reply` 給 admin 與 support（總 spec :154 寫「admin 回覆」，以 P6a 角色表為準）。
- `GET /api/v1/admin/service/tickets`：分頁、依 status 篩選、keyword（控制字元檢查）。
- `GET /api/v1/admin/service/tickets/:id`：明細含會員姓名與 email。
- `POST /api/v1/admin/service/tickets/:id/reply`：見 7.4。
- `POST /api/v1/admin/service/tickets/:id/resend`：只允許 `mail_status='failed'`，同樣鎖列。
- 頁面「客服回覆」改寫 `serviceSetting.vue`：列表 + 明細 + 回覆 textarea；移除寫死 FAQ、v-html、重複的 Header/Footer（B.2 #17 後半）。會員文字以純文字顯示。

### 7.4 回覆流程（主對話判斷）

1. 交易內 `SELECT … FOR UPDATE` 鎖 ticket；`status≠0` → 409（重複送出只會成功一次）。
2. 寫入 reply、status=1、replied_by、replied_at；COMMIT。
3. **COMMIT 之後**呼叫 `mailer.send`（不在交易內）。信件 HTML 中的回覆與原問題全部 HTML escape，換行轉 `<br>`。
4. 成功 → `mail_status='sent'`；失敗 → `mail_status='failed'`，API 仍回 200 並帶 `mail_status`，後台顯示「寄送失敗，可重寄」。
5. 收件者為 ticket 所屬會員目前的 email。

### 7.5 寄信設定

沿用 `backend/src/utils/mailer.js`。`backend/.env.example` 補上 `MAIL_DRIVER=smtp` 等變數（目前缺，照它建 .env 會落到 sendgrid）。

## 8. 共通規則

### 8.1 多行文字規則

現有 `NO_CONTROL_CHARS` 會擋 `\n`，不能用在 textarea 欄位。新增 `MULTILINE_TEXT`：允許 `\t \n \r`，拒絕其餘 C0 控制字元與 `\u007f`。套用於：異動內容、FAQ answer、客服 message、reply、優惠券 description。單行欄位（主旨、FAQ question、category、keyword、優惠券代碼）用 `NO_CONTROL_CHARS`。違反 → 400，訊息走 `userMessage`（GC11）。

### 8.2 錯誤碼

驗證 400、未登入 401、無權限 403、不存在 404、狀態或唯一衝突 409、待回覆超量 429。所有新/修端點不得把 23503、23505、22021 漏成 500。

### 8.3 前端

- 新頁一律用 `tradeRequest` 與既有 401 導回後台登入的模式。
- B.2 #22：收到 403 時重取 permissions 並更新選單（新頁會遇到角色在使用中被改的情況）。

## 9. 收進的既有待辦

| 來源 | 內容 | 處理 |
|---|---|---|
| B.2 #1 | notification INSERT 23503 → 500 | §3.2、§3.3 |
| B.2 #11 | 刪商品 23503 防禦無測試 | P6a 報告認定該分支正常路徑不可觸發（`controllers/product.js:1514-1517`）；實作者可用測試內臨時 FK 表等手法觸發，手法寫入報告；不可行則維持已知缺口。多列死鎖仍為推定，不處理 |
| B.2 #17 | 頁尾 FAQ 隱藏、serviceSetting 雙層 Header | §6.3、§7.3 |
| B.2 #18 | 中介層訊息含參數名 | 處理 `middlewares/admin/index.js` 中優惠券相關兩處（綁定券列表、解除綁定），並一併處理不在 #18 但同問題的 `middlewares/coupon/index.js`；其餘行不動，報告註明 |
| B.2 #22 | 403 不重取 permissions | §8.3 |
| B.2 #26 | change-info、promotions 控制字元 500 | §3.2、§3.3 |
| P6a §13 #12 | 「已逾時」篩選只含已結轉 | 改為與列表 `is_overdue`（`backend/src/utils/orderRead.js:14`，含「非付款進行中」條件）一致的衍生狀態，並 OR 已結轉；「待付款」篩選同時排除逾時訂單（P6a spec §13 #12） |

## 10. 權限變更

- 新增 `faq:write`：admin、support（主對話判斷：support 處理客人問題，最常需要更新 FAQ）。
- `service:reply` 開始有路由使用。
- 同步更新：`backend/src/utils/permissions.js`、`tests/permission_table.py`、`tests/test_permission_matrix.py` 的 ENDPOINTS（新端點；`coupons.get` 的 `passed=400` 與 changeinfo/promotions/coupons 修好後會改變的預期值）。目前沒有 `p6b=True` 格。V7 的角色 CHECK 不受影響。

## 11. 測試

- 新檔（扁平，沿用慣例）：`tests/test_admin_promotions.py`、`test_admin_coupons.py`、`test_admin_changeinfo.py`、`test_faq.py`、`test_service.py`；e2e：`e2e/test_admin_promotions.py`、`test_admin_coupons.py`、`test_admin_changeinfo.py`、`test_admin_faq.py`、`test_service_flow.py`（會員送出 → 後台回覆 → Mailpit 收到信且內容已 escape）。
- **互蓋回歸**：同一行程同時有促銷與異動，對任一類做 upsert/patch/delete，另一類不變，`tour_base` 對應欄位不變。
- **會員端不變**：`tests/test_seed.py` 的 notification 計數與既有會員端測試全部維持綠。
- **並行（GC21）**：同一 ticket 兩個回覆請求 → 一個 200、一個 409、Mailpit 只有一封；券額修改與結帳套用的競爭。用 holder + `wait_until_blocked_by`，不用 sleep。
- **寄信失敗路徑**：做法由實作者決定（例如測試專用設定讓 SMTP 指向不存在的 host），但不得讓 mailpit 停機影響其他測試；不可行則記為已知缺口。
- **Mailpit helper**：抽到 `tests/conftest.py` 共用，三處既有副本改用它（GC17 列出）。
- 權限矩陣涵蓋所有新端點 × 5 種角色（admin、product_manager、marketing、support、User）。
- 測試資料沿用各類既有前綴（行程 `p3-`、券 `P4`、矩陣使用者 `p0-`），新表資料用 `p6b-`；seed 帳號唯讀（GC9）；新 migration 更新 `tests/test_migrations.py`。
- 突變驗證：每個 bug 修正至少一次「改壞 → 目標測試變紅 → 還原」。

## 12. 流程與完成標準

- 與 P6a 相同：子代理驅動、每個 task 使用者確認、紅綠 commit、雙審門檻依 CLAUDE.md。
- 完成標準：乾淨環境（使用者自行 `docker compose down -v`）連跑全綠；branch、main、tag CI 全綠；`docs/reports/phase-6b.md`（沿用 P6a 報告骨架）；README 加一列；P6a spec :347 的手動走查在 P6b 結束後跑一輪並記錄。

## 13. 留給實作者

- 各頁的版面、元件拆分、分頁元件沿用方式。
- promo_price 取整與 seed 的一致化細節（§3.1）。
- `DELETE /promotions` 對不存在行程的回應（§3.2），以現有契約為準。
- coupon.code 唯一比對是否忽略大小寫（§4.1）。
- 寄信失敗的測試手法（§11）。
- migration 的切分（一支或多支）。

## 14. 計畫階段修訂（2026-12-04）

計畫 `docs/superpowers/plans/2026-12-04-p6b-admin-completion.md` 起草與審查後，與上文不同或補充的決定（括號內為計畫的決定編號與 Task）：

1. **促銷與異動 GET 改為 `{ data, total }`**（D1；Task 2、3）：取代 §3.2「現況保留」的回應形狀；只列有促銷紀錄的行程這點不變。新頁面需要總數分頁，兩支 API 先前沒有前端使用。
2. **notification 寫入一律先依 `tour_id` 取 `tour` 的 `FOR KEY SHARE`**（D2；Task 2、3）：§3.4 的具體做法。§9 B.2 #11 的多列死鎖因此在結構上消除，但**仍為推定**（未以並行測試證明），`docs/lock-order.md`「檢查結果」第 9 點只補註、不改為已解決。
3. **促銷期間只收 `YYYY-MM-DD`，結束日寫成 `23:59:59`**（D3；Task 2）：`tour_base` 以 UTC 比對，台北時間看會晚 8 小時開始與結束；沿用 `docs/reports/phase-1.md:326` 使用者 2026-11-01 維持現狀的裁決，報告附錄 B 記錄。
4. **優惠券改金額另對 `coupon` 列取 `FOR UPDATE`**（D6；Task 6）：補充 §4.3，擋住改金額期間新指派並立即套用。
5. **寄信途中程序中斷時 `mail_status` 停在 NULL、無法重寄**（D12；Task 16）：首次回覆與重寄皆然，列為已知限制寫進報告附錄 B。
6. **`replied_at` 維持 `TIMESTAMP`**（D13；Task 14）：與全 schema 一致，不改 `TIMESTAMPTZ`。
7. **FAQ 重排只限單一分類，`category` 必填**（D14；Task 12）：取代 §6.2「同一分類（或全部）」。
8. **異動 GET 的 `create_date` 不再生效**（D17；Task 3）：原本 timestamp 等值比對幾乎查不到，且壞日期回 500。
9. **訂單篩選 `payment_status` 新增 `pending`／`overdue`，數字值語意不變**（D18；Task 11）：§9 P6a §13 #12 的 API 形狀。
10. **異動 POST 對「已有促銷」不再擋、已有異動改回 409、驗證訊息分欄位**（M2；Task 3）：補充 §3.3（現況另有這兩個錯誤）。
11. **FAQ 初始資料：「行程安排相關」兩題依答案改寫題目，去掉 `Q : `／`A : ` 前綴**（M6、D15；Task 12）：§6.1 所稱的「重複」實為兩類同題不同答，且前者題目與答案不符。
12. **會員中心「聯絡客服」分頁對工作人員隱藏**（D21；Task 17）：`userStore.isStaff`（與 router 守衛一致；角色未載入時不判為工作人員）時側欄不列，直接開網址只顯示說明；補充 §7.2。
13. **整分支 final review 與修正移到乾淨環境全量 CI 之前**（D22；Task 18–20）：補充 §12；乾淨環境之後只剩報告定稿與手動走查紀錄，走查若需改程式，由使用者決定是否再 `down -v`。手動走查一律用新註冊帳號與 `p6b-`／`p3-`／`P4` 前綴資料，不改 seed 帳號、不動 V11 初始 7 筆 FAQ。
