# P6a 後台核心 設計（Spec）

> 日期：2026-11-27 · 狀態：**已核准**（2026-11-27 使用者核准；已經 builder check）
>
> - **上位文件**：`docs/superpowers/specs/2026-10-15-tripeasy-rebuild-design.md`（以下稱「總 spec」）的 §4 P6 列、§4.2 測試策略、「階段完成標準」。
> - **前一階段**：`docs/reports/phase-5.md`（以下稱「P5 報告」）附錄 B；上鎖順序以 `docs/lock-order.md` 為準；契約為 `docs/db-contract.md`（以下稱「契約」）。
> - **P6 拆段**：P6 拆成 P6a（本文件，後台核心）與 P6b（營運功能），各自走完整流程。
>
> **標記：**
> - **【使用者定】**：使用者在 2026-11-27 的 brainstorming 中明確決定的事。
> - **【Claude 定】**：起草時由 Claude 決定，格式是「決定 — 理由 — 若錯的代價」，審閱時可以推翻。
> - **（讀碼推定）**：只讀了程式碼、沒有實際跑過；計畫裡對應的步驟要先驗證，不符就停下來回報。本文件的現況描述都屬於這一類，來源是 2026-11-27 的三次 reader 盤點。

## 0. 目的

讓後台可以由「不同職務的工作人員」從前端實際操作：管理商品、處理訂單（查詢、退款、取消）、管理會員與角色。權限用一張「角色 × 功能」對照表定義，後端、前端選單、測試三者都以同一張表為準。同時修掉商品後台 API 的一批既有錯誤，並收掉 P5 報告附錄 B 中屬於後台核心的待辦。

這是作品集重建，P6a 的展示重點是：**權限矩陣的參數化測試**（每個角色對每支後台 API 各測一次）、**有金流狀態的取消規則與併發測試**、**後台上架 E2E**。

**P6a 主線 E2E**：商品管理員登入 → 後台新增行程（含圖片）並上架 → 前台搜尋看得到 → 會員購買並付款（沿用 P4）→ 客服登入 → 後台訂單列表找到該訂單 → 退款 → 會員的「我的訂單」顯示「已退款」。

## 1. 範圍

### 要做（goals）

1. **多角色與權限對照表**【使用者定：多角色＋對照表；做法 A：寫死在程式】：五種角色（§2），後端以權限而非角色名稱判斷，前端依權限顯示選單與守衛路由。
2. **會員與角色管理**：會員列表（搜尋、分頁、顯示角色）、會員詳情、換角色；不能改自己的角色、不能讓 admin 歸零。
3. **訂單管理**：後台訂單列表與詳情（新 API）、退款（沿用 P4 R2）、手動取消【使用者定：只限待付款；會員取消自己的、客服與 admin 取消任何人的；已付款走退款】。
4. **商品管理**：修掉 §6.1 的全部錯誤；刪除規則【使用者定：有訂單或購物車引用的行程不能硬刪，回 409 改用下架；可刪的整筆包在交易裡】；新增圖片上傳 API【使用者定：編輯 API 照舊只收網址】；後台列表、新增、編輯畫面。
5. **後台前端**【使用者定：獨立版面、Bootstrap 5、四塊都是真的能操作的畫面】。
6. **P5 附錄 B 中屬於 P6a 的項目**（§8）。

### 不做（non-goals）

- **P6b 的範圍**：促銷、優惠券、異動通知的功能修正（含異動通知 PATCH 必回 400、優惠券 PATCH/DELETE 500）、自動下架與逾時排程、客服功能與 `serviceSetting.vue` 的 `v-html`、站內通知與寄送、等級升級、回饋比例輸出、中英國家對照（P3 N5）。P6a 只把這些既有路由**換成權限守衛**（§3.3），不修它們的行為。
- 權限可在後台編輯（做法 B，已否決）。
- 工作人員帳號同時當會員購物。工作人員角色打會員端 API 一律 403，和現在的 admin 一樣。
- 停權、帳號鎖定管理。
- 商品刪除房型（§6.2 第 4 點）。
- P7 部署相關（`.env.example` 的 seed 密碼、藍新測試商店、cloudflared）。
- 附錄 B 中未列在 §8 的項目，留 P6b 或之後。

### 反目標（做了也算失敗）

- 只靠前端守衛擋權限。後端的權限檢查才是唯一的防線，前端只負責畫面好不好用。
- 權限矩陣測試去斷言「業務成功」，導致 P6b 尚未修好的端點讓 P6a 的測試變紅，或被迫把 P6b 的修正拉進來。矩陣只測「有沒有過權限這一關」（§9.1）。
- 任何一種操作順序可以讓系統裡沒有 admin（含併發）。
- 改壞既有 959 個測試的意義。必須修改的既有測試要在報告逐條列出理由（例如 §6.3 的刪除測試）。
- 手動取消與付款成功通知撞在一起，造成「已取消但錢收了」又沒有任何紀錄。

## 2. 角色與權限對照表【使用者定】

### 2.1 角色

| 角色值（DB） | 名稱 | 說明 |
|---|---|---|
| `admin` | 超級管理員 | 沿用現有值，既有 seed 與測試不用改名 |
| `product_manager` | 商品管理員 | 新增 |
| `marketing` | 行銷 | 新增 |
| `support` | 客服 | 新增 |
| `User` | 一般會員 | 沿用現有值（首字大寫），不能進後台 |

### 2.2 權限

| 權限 | admin | product_manager | marketing | support |
|---|:-:|:-:|:-:|:-:|
| `product:read` | ✅ | ✅ | — | ✅ |
| `product:write` | ✅ | ✅ | — | — |
| `changeinfo:read` | ✅ | ✅ | — | ✅ |
| `changeinfo:write` | ✅ | ✅ | — | — |
| `promotion:read` | ✅ | — | ✅ | ✅ |
| `promotion:write` | ✅ | — | ✅ | — |
| `coupon:read` | ✅ | — | ✅ | ✅ |
| `coupon:write` | ✅ | — | ✅ | — |
| `member:read` | ✅ | — | ✅ | ✅ |
| `order:read` | ✅ | — | — | ✅ |
| `order:refund` | ✅ | — | — | ✅ |
| `order:cancel` | ✅ | — | — | ✅ |
| `role:write` | ✅ | — | — | — |
| `service:reply` | ✅ | — | — | ✅ |

- `service:reply` 先定義在表裡，P6a 沒有任何端點使用，留給 P6b 的客服。
- **【Claude 定】行銷沒有 `product:read`** — 照使用者核准的表；P6b 做促銷時若需要選行程，再回頭加 — 若錯的代價：P6b 改一行對照表並更新矩陣測試。
- **【Claude 定】會員的優惠券列表算 `coupon:read`、解除綁定算 `coupon:write`** — 它們是優惠券操作，不是會員資料 — 若錯的代價：客服在 P6a 不能解綁券，要改對照表。

### 2.3 程式上的單一來源

- 後端新增一個檔案（例如 `backend/src/utils/permissions.js`），內容就是 §2.2 的表（角色 → 權限陣列）與 §2.1 的角色清單，匯出 `ROLES`、`STAFF_ROLES`、`permissionsOf(role)`。
- Validator 的 `supportedRoles` 改為從這個檔案取得。
- 測試另寫一份「預期表」常數（照抄 §2.2），並有一個測試比對它和後端實際行為（透過矩陣測試）。不讓測試去 import 後端的表，否則改錯表時測試也跟著錯。

## 3. 後端：權限

### 3.1 資料庫（V7 migration）

1. `user.role` 加 CHECK：`role IN ('admin','product_manager','marketing','support','User')`。（P3 C4）
   - migration 開頭先預檢：`SELECT role, count(*) FROM "user" GROUP BY role`，有不在清單內的值就中止並列出，不自動改。（沿用 V6 的預檢風格）
2. 訂單「無折扣」統一成 NULL（§8 第 2 點）。
3. 計畫階段若發現需要新增索引（例如後台訂單列表的篩選），一併放進 V7。

### 3.2 中介層

- 新增 `requirePermission(...perms)`：掛在 `auth` 之後，`req.user.role`（每次請求從 DB 讀，沿用現狀）沒有其中**任一**權限就回 403「您沒有權限進行此操作」（沿用現有訊息）。
- **順序規定**：每條後台路由都是 `auth → requirePermission → 上傳（multer）→ validator → controller`。現況已是 `auth → authRole → 其餘`（讀碼推定），只要原地替換。新增的圖片上傳端點也照這個順序，未授權者不會觸發檔案解析。
- `authRole('User')` 的會員端路由**不改**，三種新工作人員角色在那裡一律 403。

### 3.3 端點 → 權限（全部後台路由的單一來源）

既有路由（`authRole('admin')` 全部換掉）：

| 方法 路徑（`/api/v1/admin` 之後） | 權限 | 備註 |
|---|---|---|
| GET `/members` | `member:read` | §4.1 擴充 |
| GET `/members/:user_id` | `member:read` | |
| GET `/members/list/:user_id` | `member:read` | 與上一支重疊，保留不動 |
| PATCH `/members/roles` | `role:write` | §4.2 改寫 |
| GET `/members/:user_id/coupons` | `coupon:read` | |
| DELETE `/members/:user_id/coupons/unbind` | `coupon:write` | §8 第 3 點修正 |
| POST/GET/PATCH/DELETE `/change-info` | 讀：`changeinfo:read`；其餘：`changeinfo:write` | 行為留 P6b |
| POST `/orders/:order_id/refund` | `order:refund` | 沿用 P4 |
| POST `/product/add` | `product:write` | |
| GET `/product` | `product:read` | §6.4 補總筆數 |
| GET `/product/:tour_id` | `product:read` | |
| PATCH `/product/status` | `product:write` | |
| PATCH `/product/:tour_id` | `product:write` | |
| DELETE `/product` | `product:write` | §6.3 |
| GET `/promotions` | `promotion:read` | 行為留 P6b |
| POST `/promotions/upsert`、DELETE `/promotions` | `promotion:write` | 行為留 P6b |
| GET `/coupons`、GET `/coupons/:coupon_id` | `coupon:read` | 行為留 P6b |
| POST `/coupons`、PATCH `/coupons/update/:coupon_id`、PATCH `/coupons/expiry`、DELETE `/coupons`、POST `/coupons/assign` | `coupon:write` | 行為留 P6b |

新增路由：

| 方法 路徑 | 權限 | 章節 |
|---|---|---|
| GET `/api/v1/admin/orders` | `order:read` | §5.1 |
| GET `/api/v1/admin/orders/:order_id` | `order:read` | §5.1 |
| POST `/api/v1/admin/orders/:order_id/cancel` | `order:cancel` | §5.2 |
| POST `/api/v1/admin/product/images` | `product:write` | §6.5 |
| POST `/api/v1/user/orders/:order_id/cancel` | `authRole('User')`，只能取消自己的 | §5.2 |

這張表就是矩陣測試（§9.1）的參數來源。

### 3.4 登入回應帶角色與權限

- Email 登入、Google 登入、`login/status` 三個入口的 `user` 物件都加上 `role` 與 `permissions`（陣列，從 §2.3 計算）。註冊不會自動登入（讀碼推定），不用改。
- 前端以 `login/status` 為準（頁面載入與登入後各取一次），不信任 localStorage 裡的舊值。

## 4. 後端：會員與角色

### 4.1 會員列表

- GET `/admin/members` 回傳加上 `role` 與 `total`；支援 `keyword`（姓名或 email，ILIKE）與 `role` 篩選；`lang`、`page`、`limit` 改為選填並給預設值。
- 排序 `created_at DESC, user_id` 加上 tie-break；資料和 `total` 用同一個查詢取得（例如 `COUNT(*) OVER()`），避免兩次查詢之間資料變動。

### 4.2 換角色

- Body 格式不變：`{ user_ids: UUID[], role }`；`role` 接受 §2.1 的五個值，另保留小寫 `'user'` 轉成 `'User'` 的相容行為。
- **不能改自己**：`user_ids` 含操作者本人 → 400【Claude 定】— 自己降級是誤操作的高風險來源，要改請另一位 admin 處理 — 若錯的代價：放寬一條檢查。
- **admin 不能歸零**（含併發）：
  1. `BEGIN`
  2. `SELECT user_id FROM "user" WHERE role = 'admin' ORDER BY user_id FOR UPDATE` 鎖住所有 admin 列，讓同時進行的降級排隊。
  3. 計算「目前 admin 中，不在這次降級名單裡的人數」；若這次要把 admin 改成別的角色且結果為 0 → `ROLLBACK`，409「至少要保留一位超級管理員」。
  4. 一次 `UPDATE ... WHERE user_id = ANY($1)`（取代現在不在交易內的 `Promise.all` 逐筆更新），`COMMIT`。
- `user` 表在 lock-order 的第一位，這條路徑只鎖 `user`，在 `docs/lock-order.md` 新增一節。
- 改角色立即生效（role 每次請求從 DB 讀，已有測試）。

## 5. 後端：訂單

### 5.1 後台訂單列表與詳情

- GET `/admin/orders`：篩選 `payment_status`（可多選）、`keyword`（訂單編號或會員 email）、建立日期區間；`page`、`limit`；回傳 `total`。排序 `created_at DESC, order_id`，資料與總數同一個查詢取得。
- 列表每筆帶：訂單編號、會員姓名與 email、建立時間、應付金額、狀態、是否逾時（沿用 P5 用 `now()` 計算、不寫入的方式）、第一個商品名稱（可能為 NULL，前端要處理）。
- GET `/admin/orders/:order_id`：訂單、明細、付款紀錄、折扣（券或點數）、這筆訂單相關的點數紀錄、會員基本資料。不存在 → 404。
- 狀態值沿用 V1：-1 剛建立、0 待付款、1 已付款、2 已取消、3 已退款、4 付款逾時（讀碼推定）。

### 5.2 手動取消【使用者定：只限待付款】

會員端（取消自己的）與後台（取消任何人的）共用同一個函式，例如 `cancelOrder(client, orderId, userId|null)`，流程：

1. `BEGIN`
2. `lockOrder(client, orderId, userId)`：會員端帶 `userId`，查無或不是自己的 → 404（沿用 P5 防越權的回法）。
3. 狀態不是 -1 或 0 → 409「只有待付款的訂單可以取消」。已付款的訂單請走退款。
4. `expireIfOverdue`：若剛好已經逾時，就轉成 4 並 `COMMIT`，回 409「訂單已逾時」。【Claude 定】— 逾時判斷是延後寫入的，先讓它照 P4 的規則落地，狀態才不會因為誰先看到而不同 — 若錯的代價：改成直接取消，狀態碼改一處。
5. **付款進行中**（`paymentInProgress` 為真）→ 409「付款處理中，請稍後再試」。【Claude 定】— 沿用 P4 逾時的同一條規則：藍新付款進行中時不改狀態，避免付款成功通知打到已取消的訂單、變成要人工退款 — 若錯的代價：客服在付款視窗（預設最長 10 分鐘）內無法取消，要等。
6. `setOrderStatus(2)` → `releaseReservations` → `clearOrderDiscount`，`COMMIT`，回 200。
- 鎖順序：只鎖 `orders`（規範第 2 位），其後的寫入屬於 lock-order 例外 A。在 `docs/lock-order.md` 新增一節。
- 付款成功通知打到已取消的訂單：沿用 P4 §5.5 第 7 步「非待付款訂單的通知只記錄」，本階段不改。

### 5.3 退款

沿用 P4 R2（`refundOrder`），只把守衛換成 `order:refund`，行為不變。

## 6. 後端：商品

### 6.1 要修的錯誤（讀碼推定，行號以 `backend/src/controllers/product.js` 為準）

1. PATCH `/:tour_id` 把 `status` 寫死成 2（:1231），每次編輯都把行程下架 → 編輯不再動 `status`，上下架只走 PATCH `/status`。
2. 餐廳營業時間更新（:1290-1297）沒有 await、同一天的多個時段互相覆蓋、無法新增或刪除時段。
3. 房型 UPDATE 沒有 `WHERE` 房型 id（:1322-1327），同一家飯店的所有房型被寫成同一組值；`map` 沒有回傳值，`rowCount` 判斷無效。
4. 房型欄位對調（:1326，`capacity` 收到數量、`room_count` 收到人數）。
5. POST 與 PATCH 的房型欄位名不一致（POST：`title / capacity / room_count / image / image_desc`；PATCH：`name / quantity / capacity / image_url / description`）。
6. 菜單只有 POST 會寫入，GET 與 PATCH 都不讀寫。
7. 詳情的 `food.link_url` 讀了不存在的 `restaurant.web_url`（:1151），永遠是 undefined。
8. PATCH 結尾少了 else，某些情況不回應；`tour_product` 缺少時直接 500。
9. PATCH `/status` 沒有交易（`Promise.all`），而且上架和下架都回「上架成功」。
10. DELETE 沒有交易、沒有子表的行程沒被刪卻回 200、FK 失敗時前面已提交的刪除無法回滾（§6.3）。
11. 圖片上傳中介層的檔案數上限註解（7）和實際設定（15）不一致，以實際需要的 10 個欄位為準修正註解或設定。
12. GET 列表的 `create_date` 用 timestamp 等值比對（:1066-1069），幾乎查不到 → 改成以日期比對。

### 6.2 PATCH `/:tour_id` 的新規則

1. 欄位名稱統一成 POST 的版本【Claude 定】— POST 是新增商品的唯一入口，前端表單新增與編輯共用同一組欄位 — 若錯的代價：沒有任何前端在用 PATCH（讀碼推定），改名不影響現有畫面。
2. 營業時間：整份取代（刪掉該餐廳的全部時段再新增）。
3. 菜單：整份取代。計畫階段先確認 `restaurant_menu` 沒有被其他表引用，有的話停下來回報。
4. 房型：帶 `hotel_room_id` 的更新（`WHERE hotel_room_id AND hotel_id`），不帶的新增；本階段不支援刪除房型【Claude 定】— 房型可能被訂單或購物車引用，刪除規則要另外想 — 若錯的代價：管理員要用「把房間數改成 0」代替。計畫階段先確認房型有沒有被引用。
5. 詳情 GET 補上菜單與 `hotel_room_id`，讓前端編輯頁能完整回填。
6. 整個 PATCH 包在一個交易裡。

### 6.3 刪除規則【使用者定】

DELETE `/product`（body `tour_ids[]`）整批要嘛全部刪掉，要嘛全部不動：

| 引用 tour 的表（讀碼推定，V1 全部 FK 都沒有 ON DELETE） | 處理 |
|---|---|
| `order_item` | **擋**：有任何一筆 → 409 |
| `cart_item` | **擋** |
| `review` | **擋**【Claude 定】— 有評論表示曾經有人買過，屬於要保留的歷史 — 若錯的代價：改成一起刪 |
| `hidden_play` | **擋**【Claude 定】— 同上，是會員產生的內容 |
| `favorite` | 在交易內一起刪【Claude 定】— 收藏只是書籤，刪掉不損失資料 — 若錯的代價：改成擋 |
| `notification`（促銷、異動通知） | 在交易內一起刪【Claude 定】— 行程不存在，它的促銷與異動也沒有意義 |
| `tour_detail`、`restaurant`（含 `restaurant_business`、`restaurant_menu`）、`hotel`（含 `hotel_room`） | 在交易內一起刪（行程本身的子資料） |

- 流程：`BEGIN` → `SELECT ... FROM tour WHERE tour_id = ANY($1) ORDER BY tour_id FOR UPDATE` → 檢查「擋」的表，任何一筆命中 → `ROLLBACK`，409，回應列出被擋的 `tour_id` 與原因 → 依序刪子孫表與 tour → `COMMIT`。
- 不要求行程先下架【Claude 定】— 使用者定的規則是「有訂單或購物車引用就擋」，沒有要求先下架 — 若錯的代價：多一條 409 檢查。
- 併發（builder check 讀碼結果）：加入購物車寫 `cart_item` 時，FK 檢查會對 `tour` 取 `FOR KEY SHARE`，和刪除的 `FOR UPDATE` 互斥，所以兩種先後都會排隊而不是撞在一起：
  - **購物車先寫入**：刪除的 `FOR UPDATE` 等購物車交易提交，之後檢查看到新的 `cart_item` → 刪除回 409。
  - **刪除先鎖住 `tour`**：加入購物車在 FK 檢查上等待，刪除提交後購物車丟 23503。**會員端 `POST /user/trade/cart`（`controllers/cart.js`）要把 23503 轉成 404「查無此行程」**，不能回 500【Claude 定】— 這是刪除功能帶出來的競爭，修在購物車端是唯一能讓使用者看到正確訊息的地方 — 若錯的代價：會員端多一個錯誤分支。`docs/lock-order.md` §9（購物車）同步補一句。
  - 刪除端仍把 23503 轉成 409，當作防禦。
- **併發測試要有決定性**：測試自己開一個 DB 連線模擬其中一方並持鎖，另一方發 API 請求後用 `pg_stat_activity` 確認它卡在鎖上，再提交持鎖的一方，斷言 API 的回應。兩種先後各一個測試。
- `tour` 不在 lock-order 的規範清單裡，在 `docs/lock-order.md` 新增一節說明。
- **既有測試要改**：`tests/test_product_routes.py:79-89` 現在斷言「沒有子表的行程也回 200」，其實行程沒被刪。改成斷言行程真的不見了；報告列出這條修改。
- 計畫階段要重新 grep 一次所有 migration 的 FK，確認上表完整。

### 6.4 列表

GET `/admin/product` 補 `total`，排序加 tie-break，資料與總數同一個查詢取得。

### 6.5 圖片上傳 API【使用者定】

- POST `/admin/product/images`：multipart，欄位 `images`（一次最多 10 張，每張 5MB，沿用現有限制），回傳 `[{ url }]`。
- 沿用 `utils/storage` 的介面；測試與 E2E 用 `STORAGE_DRIVER=local`。
- PATCH 照舊只收網址；前端編輯頁換圖時先打這支、拿到網址再送 PATCH。
- 新增商品（POST `/add`）維持現行 multipart 一次上傳 10 個欄位，不改。

## 7. 前端

### 7.1 版面與路由

- 後台獨立版面（例如 `AdminLayout.vue`）：左側選單、上方顯示目前登入者與角色、登出。網址沿用 `/admin/manage/*`。
- 頁面：
  - 首頁（`dashboard`）：顯示角色和可用功能的入口。不做統計圖表。
  - 商品：列表（篩選、勾選批次上下架、刪除）、新增、編輯（依 `product_item` 顯示行程／餐廳／飯店的子表單）。
  - 訂單：列表（篩選、分頁）、詳情（退款、取消按鈕依狀態與權限顯示）。
  - 會員：列表（搜尋、角色篩選、分頁）、詳情（換角色）。
  - 既有的 `website`、`service` 頁留給 P6b，P6a 先從選單隱藏，路由加守衛（只有 admin 進得去）。
- 沿用 Bootstrap 5、bootstrap-icons、sweetalert2，不新增套件。

### 7.2 守衛與選單

- 路由的 `meta.permission` 寫這一頁需要的權限；全域 `beforeEach` 檢查：沒登入 → 登入頁；沒有該權限 → 有任何後台權限的導回後台首頁，一般會員導回網站首頁。
- 選單只顯示有權限的項目；按鈕（例如退款、刪除）也依權限顯示。
- Header：工作人員看到「後台」入口。【Claude 定】工作人員角色的「會員中心」與「購物車」入口隱藏 — 這些 API 對工作人員一律 403，顯示出來只會報錯 — 若錯的代價：多一個隱藏條件。
- `api.js` 的 401 攔截加上 `/admin` 前綴，後台的 401 也導回登入頁。

### 7.3 會員端

- 我的訂單：待付款的訂單（-1、0，且未逾時）顯示「取消訂單」按鈕，確認對話框後打 §5.2 的會員端 API，成功後重新載入。
- `/admin/personalOrder` 空頁改為導向會員中心的訂單分頁（P5 附錄 B.0）。

## 8. P5 附錄 B 收進 P6a 的項目

1. 會員手動取消訂單（B.0）→ §5.2、§7.3。
2. 「無折扣」有 NULL 與 `'none'` 兩種寫法（B.2）→ 統一成 NULL：V7 把既有 `'none'` 轉成 NULL，並改掉寫入 `'none'` 的程式。【Claude 定】— `clearOrderDiscount` 已經用 NULL — 若錯的代價：計畫階段找到寫入點後若有理由用 `'none'`，回頭改裁決。
3. `admin.js:274` 解除綁定會刪掉保留中的券（B.2）→ 只能解除「未使用、未保留」（status 0、`order_id` 為 NULL）的券，其他回 409；改為交易內先 `FOR UPDATE` 鎖 `user_coupon` 再刪，更新 lock-order §10 的已知限制。
4. 會員訂單列表：COUNT 與資料不同快照、排序沒有 tie-break、`first_item` 可能為 NULL（B.2）→ 和 §5.1 用同一種寫法修正。
5. 取消路徑的點數釋放沒有測試（B.2）→ §9.3 補上。
6. 會員中心側欄 `router.replace` 改 `router.push`，並補 E2E（使用者在 P5 決定延到 P6）。
7. `frontend/src/utils/api.js:218`、`:657` 兩個既有 eslint 錯誤（B.3）→ 本階段會改到這個檔案，順手修掉。
8. `docs/db-contract.md` 中本階段有碰到的段落，過期行號一併更新。

## 9. 測試（總 spec §4.2 四層）

### 9.1 權限矩陣（展示重點）

- 參數：§3.3 的每一支後台端點 × 五種角色（含 `User`）。
- 每格斷言：沒有權限 → 403，且 DB 沒有變化；有權限 → **不是 401、也不是 403**，並等於表格裡為這支端點寫下的「通過守衛後的預期狀態碼」（例如送空 body 預期 400、GET 預期 200）。這樣 P6b 尚未修好的端點不會讓矩陣變紅。
- 另外每支端點不帶 token → 401（沿用 `tests/test_member_auth.py:288-301` 的寫法）。
- 每格測試名稱要能直接看出「角色 × 端點」，報告裡附一張矩陣結果表。
- 權限檢查在上傳之前：未授權角色打 POST `/product/add`、`/product/images` 帶檔案，回 403 且儲存區沒有新檔案。
- 三種新工作人員角色打會員端 API → 403（沿用 `tests/test_member_auth.py:304-311` 的參數化）。
- 登入三個入口回傳的 `role` 與 `permissions` 正確。

### 9.2 角色

- 不能改自己 → 400。
- 只剩一位 admin 時降級他 → 409，DB 不變。
- **併發**：兩位 admin 同時互相降級，恰好一個成功、一個 409，結束時至少一位 admin。
- CHECK 約束：直接寫入非法角色會被 DB 拒絕；V7 在 seed 上可以正常套用。

### 9.3 訂單

- 取消：-1、0 可以取消；1、2、3、4 → 409；別人的訂單（會員端）→ 404；剛好逾時 → 轉 4 並回 409；付款進行中 → 409。
- 取消後：保留中的點數紀錄刪除、券回到未使用、折扣欄位為 NULL。
- **併發**：同一筆訂單同時取消兩次，恰好一個成功；取消與結帳摘要（會鎖同一筆訂單）同時發生，結果一致、沒有死結。
- 後台列表：篩選、分頁、`total` 與資料一致、排序穩定；詳情 404。
- 退款：沿用 P4 的 15 個測試，只確認守衛換成權限後客服也能退款。

### 9.4 商品

- §6.1 每一個錯誤都要有一個先紅後綠的回歸測試。
- 刪除：每一種「擋」的表各一個 409 測試（且什麼都沒刪）；可刪的行程（含所有子孫表、收藏、通知）真的全部消失；批次中有一筆被擋時全部不動；併發加入購物車的兩種先後（§6.3）：購物車先寫入 → 刪除回 409；刪除先鎖 → 購物車回 404，兩邊都不能回 500。
- 圖片上傳：成功回網址、超過張數或大小 → 400。

### 9.5 E2E

- §0 主線（後台上架 → 前台看得到 → 購買 → 客服退款 → 會員看到已退款）。
- 會員在「我的訂單」取消待付款訂單。
- 客服在後台取消別人的待付款訂單。
- admin 換角色後，被換的人重新整理，選單立即改變。
- 守衛：一般會員直接輸入 `/admin/manage/...` 被導回首頁；商品管理員看不到訂單選單、直接輸入訂單網址被導回後台首頁。
- 會員中心側欄切換分頁後，按瀏覽器的上一頁能回到前一個分頁（§8 第 6 點）。

### 9.6 seed

- seed 新增三個工作人員帳號（`product_manager`、`marketing`、`support` 各一），密碼規則沿用現有 seed（公開展示前更換，見 P7）。
- `db/seed-build/build_seed.py` 的角色轉換與筆數斷言、`tests/test_seed.py` 的 `SEED_USERS` 一起更新。
- seed 帳號唯讀的約束維持不變。需要寫入的測試一律自己建立帳號（`make_user(role=...)`）。

## 10. 流程與約束

- 照總 spec 的流程：先紅燈再綠燈、照門檻雙審、advisor、最後寫報告。報告放在 `docs/reports/phase-6a.md`。
- 本 spec 與計畫在總覽 repo 的 `main` 上提交（沿用 P4、P5 的做法）；實作時三個 repo 都開 `phase-6a` 分支，CI 的 `refs.env` 指向 `phase-6a`。
- 實作分批順序【使用者定】：權限 → 會員與角色 → 訂單 → 商品。
- 不新增前端或後端套件，除非計畫階段提出理由並經使用者同意。
- `.env` 只能由使用者修改；`docker compose down -v` 由使用者執行。
- 手動走查【使用者定】：P6a 不個別做，等 P6a、P6b 全部結束後一次手動跑完整一輪。
- `phase-6a` 同時是分支名和 tag 名時，推送要寫成 `refs/heads/...`（P5 的教訓）。

## 11. 完成標準

- §1 的要做項目都可以從前端完整操作，§9 的測試全部通過；乾淨環境連跑兩次通過；CI 在 `phase-6a` 分支上是綠的。
- 雙審沒有未處理的 Critical 或 Important。
- `docs/lock-order.md` 已補上本階段新增的四條路徑：換角色（§4.2）、取消訂單（§5.2）、刪除商品（§6.3）、解除綁定（§8 第 3 點）。
- 契約中本階段有碰到的段落已更新。
- P6a 報告定稿，附權限矩陣結果表。

## 12. 留給實作者決定

- 權限檔的檔名與匯出方式、`requirePermission` 的實作細節。
- 新 API 的回應欄位名稱沿用同一個檔案既有的風格。
- 訂單狀態的中文名稱與顏色（與 P5 會員端一致）。
- 後台各頁的版面細節、分頁元件（沿用現有的）。
- 矩陣中每支端點「通過守衛後的預期狀態碼」的具體值，計畫階段逐支跑一次確認後寫進測試。

## 13. 計畫階段修訂（2026-11-27）

寫實作計畫（`docs/superpowers/plans/2026-11-27-p6a-admin-core.md`）時讀碼與主對話裁決的結果，取代上文對應處：

1. **換角色改為「鎖內確認操作者仍是 admin」，刪除 409 計數分支**（計畫 P1；取代 §4.2「admin 不能歸零」的第 3 步、§9.2 的第 2、3 條）：`SELECT user_id FROM "user" WHERE role = 'admin' ORDER BY user_id FOR UPDATE` 之後，操作者不在這批被鎖住的 admin 列中 → 403「您沒有權限進行此操作」。加上「不能改自己」（400），每次成功的換角色結束時操作者本人仍是 admin，admin 歸零在結構上不可能，所以不再有 409「至少要保留一位超級管理員」，也刪除「只剩一位 admin 時降級他 → 409」的測試。理由：seed 的 bob 是唯讀 admin，「只剩一位」在測試環境排不出來；循序情境下 409 本來就走不到；原流程會讓已被降級的人在併發時仍完成寫入。測試改為：兩個測試自建的 admin 互相降級，恰好一個 200、一個 403，結束時兩人中恰好一位仍是 admin（bob 不動、不開 seed 唯讀例外）；另以 holder 先鎖住 admin 列，讓請求卡在 `requirePermission` 之後、鎖之前，再把操作者降級並提交，斷言 403 且目標不變。§1 反目標「任何操作順序可以讓系統裡沒有 admin」維持。
2. **無折扣 NULL 拆成 V8，seed 來源一起改**（計畫 P2；取代 §3.1 第 2 點「V7」的歸屬、補充 §8 第 2 點）：V7 只放角色 CHECK；`'none' → NULL` 另寫 `V8__p6a_no_discount_null.sql`（Flyway 不允許修改已套用的 versioned migration，而且 versioned 先於 `R__seed`，migration 的轉換碰不到乾淨 volume 的 seed）。seed 來源（`db/seed-build/extra_seed.sql` 的 13 筆 `'none'`）改成 NULL，與工作人員帳號在同一個 Task 一起改、使用者只 `down -v` 一次。程式寫入點是 `controllers/discounts.js:128` 與 `utils/trade.js:344`。**API 回應**：`computePayable` 輸出的 `discount_type: 'none'` 維持不變；`controllers/checkout.js:281`（`get_user_CheckoutOrder`）直接輸出 DB 值，原本回 `'none'` 的情境改回 `null`（前端 `pay.vue` 只比對 `coupon`／`point`，不受影響；既有測試已斷言 `null`）。
3. **PATCH 的欄位統一範圍是整個 body**（計畫 P3；補充 §6.2 第 1 點）：PATCH `/admin/product/:tour_id` 的 body 與 POST `/add` 用同一組欄位名（扁平 `product_*` 加上 `product_detail`／`product_restaurant`／`product_hotel`），圖片改為網址，不收 `product_status`；詳情 GET 的形狀不變，只補菜單與 `hotel_room_id`。`product_type`／`product_item` 不可修改（400）。房型的 `room_count` 在 PATCH 允許 0。另加 E2E：開編輯頁、不改任何欄位直接存，詳情前後相同、上架狀態不變（補充 §9.5）。
4. **既有房型的名稱不可修改**（計畫 P4；補充 §6.2 第 4 點）：`hotel_room` 沒有被任何 FK 引用，但 `cart_item.room_type`、`order_item.room_type` 以文字對應 `hotel_room.title`，`hotel_booking()` 以此計算空房（`R__views_functions.sql:538,548`）；改名會讓空房計算失準而超賣。PATCH 中帶 `hotel_room_id` 的房型，`title` 與原值不同 → 400；不帶 `hotel_room_id` 的新房型可設任意名稱。房數 0 時 `hotel_booking` 回 `room_count = 0`（只有 `count`／`sum`，沒有除法），加入購物車回「已無空房」。`restaurant_menu` 同樣沒有被 FK 引用，菜單整份取代不受影響。
5. **刪除行程與收藏競爭也要轉 404**（計畫 P5；擴大 §6.3「併發」與 §9.4）：會員端收藏 `POST /user/collection/info/:tour_id` 在刪除提交後 INSERT 撞 23503 時，比照購物車轉成 404，訊息沿用該端點既有的「查無此旅遊項目」；以同一種 holder 手法測試。評論與秘境分享要先買過，有 `order_item` 時刪除一定 409，不會競爭。
6. **解除綁定只鎖一列**（計畫 P7 經主對話更正；補充 §8 第 3 點）：`user_coupon` 有 `UNIQUE (user_id, coupon_id)`（V1 `:420`），同一會員同一張券至多一列；交易內 `FOR UPDATE` 鎖住該列，要求 `status = 0` 且 `order_id IS NULL`，否則 409。
7. **會員訂單列表的 tie-break 已存在**（計畫 P6；修正 §8 第 4 點的現況描述）：`controllers/orders.js:57` 已是 `ORDER BY o.created_at DESC, o.order_id`；仍要修的是 `COUNT` 與資料分屬兩個查詢（`:61`），以及明細的付款紀錄排序沒有 tie-break（`:115`）。
8. **矩陣不把 500 當預期值**（計畫不確定點 1；補充 §9.1 與 §12 最後一點）：每支端點「通過守衛後的預期狀態碼」只能是 validator 的 400、查無資料的 404 或唯讀 GET 的 200。找不到這種探測請求的端點（例如 P6b 尚未修好的端點只會 500），該格只斷言「不是 401、也不是 403」，並在測試與報告標記 P6b。
9. **不新增索引**（計畫 P8；§3.1 第 3 點的結論）：後台訂單列表的篩選都在 `orders` 上，資料量是展示等級，V7、V8 都不加索引。
10. **換角色的鎖改為 admin ∪ 目標一趟 `FOR NO KEY UPDATE`**（Task 6 fix round 1；取代計畫與本文件 §4.2 寫的 `FOR UPDATE` 只鎖 admin 列）：計畫寫 `SELECT … WHERE role = 'admin' ORDER BY user_id FOR UPDATE` 後再 UPDATE 目標。審查發現兩種死鎖（40P01 → 500）：(a) 三方交錯：T1 的快照不含剛被升成 admin 的 Z，T2 含 Z，Z 的 id 較小且是 T1 的目標時成環；(b) `controllers/coupon.js:209-214` 把券綁給多位 admin 的多列 INSERT 依傳入順序對 `user` 列取 FK 的 KEY SHARE，與 admin 列的 `FOR UPDATE` 互卡（P4 也踩過，所以鎖 `user` 列要用 `FOR NO KEY UPDATE`）。實作改為 `WHERE role = 'admin' OR user_id = ANY(目標) ORDER BY user_id FOR NO KEY UPDATE`，鎖後明確檢查操作者那一列存在且 `role = 'admin'`，之後只 UPDATE 已鎖的列。另：`user_ids` 只收標準 8-4-4-4-12 並轉小寫，避免「不能改自己」的字串比對被大小寫、大括號、無連字號繞過。見 `docs/lock-order.md` §12。
11. **已退款的優惠券訂單，後台詳情的 `discount.coupon` 為 null（已知缺口，之後處理）**（Task 11 fix round 1 發現；補充 §5.1）：後台詳情以 `user_coupon.order_id` 反查該訂單用的券，但 `refundOrder`（`backend/src/utils/trade.js` 約 :416）退款時把 `user_coupon.order_id` 清成 NULL 以釋放券，所以退款後查不到是哪張券。金額（`money`）不受影響，走已退款分支取成功付款的實付金額。本階段不修（不動退款流程）；之後處理：退款時保留折扣紀錄，或詳情改由其他來源（例如 payment 或訂單快照）取券。`tests/test_admin_orders.py::test_admin_order_detail_refunded_coupon_is_null_known_gap` 鎖定現況，修正時一併更新。
12. **後台訂單列表的「已逾時」篩選只含已結轉的訂單（已知缺口，P6b 處理）**（Task 13 fix round 1；補充 §5.1）：現象：列表上 `is_overdue` 的訂單顯示「已逾時」，但這類訂單的 DB `payment_status` 仍是 -1／0（尚未寫成 4），選「已逾時」篩選撈不到它們，選「待付款」反而撈得到。原因：篩選依 DB 的 `payment_status`，逾時結轉（把 -1／0 寫成 4）的排程在 P6b。逾時結轉發生在任何呼叫 `expireIfOverdue`（`backend/src/utils/trade.js:210-221`，寫入 4 的語句在 :217）的操作：把已逾時的 -1／0 訂單結轉成 4，呼叫處有結帳頁的 preview 與結帳摘要（`controllers/checkout.js:182`、`:262`）、試算與取消折扣（`controllers/discounts.js:38`、`:115`）、發起藍新付款（`controllers/newebpay.js:36`）、手動取消（`utils/trade.js:459`），所以「已結轉」也包含這類訂單。本階段前端把選項文字改為「已逾時（已結轉）」並加 title 提示「只含系統已標為逾時的訂單；尚未結轉的逾時訂單列在待付款」。P6b 處理：改由後端以衍生狀態篩選（`status=overdue` 之類的條件直接用 `utils/orderRead.js` 的逾時 SQL：`payment_status IN (-1, 0) AND NOT 付款進行中 AND now() >= 期限`，待付款篩選同步排除逾時者），結轉排程上線後兩者一致。
13. **上下架的補充行為**（Task 14；補充 §6.1 第 9 點）：鎖模式照原計畫 `SELECT tour_id FROM tour WHERE tour_id = ANY($1) ORDER BY tour_id FOR UPDATE`。Task 14 曾改為 `FOR NO KEY UPDATE`（理由是避免與子表 FK 檢查的 `FOR KEY SHARE` 互卡），依使用者 2026-12-02 裁決改回 `FOR UPDATE`，所以結帳、加入購物車等子表 INSERT 會排隊等上下架，已知後果見 `docs/lock-order.md` §15。保留兩點計畫沒寫的行為：(a) 鎖定後若鎖到的列數少於去重後的 id 數（middleware 檢查之後有行程被刪），`ROLLBACK` 並回 404 `查無此項目`，與 Task 16 的「筆數不足回 404」同一模式；(b) 列表 `GET /admin/product` 的分頁預設 `limit` 維持 10（共用的 `pagingSchema` 預設為 4，本路由 fork 成 10），`limit` 上限 50 與 `keyword` 上限 100 為新增限制；`country`、`region`、`lang` 維持可用，未知參數維持被忽略（`stripUnknown`）。

14. **結帳建單前依 tour_id 預鎖行程**（Task 14 fix round 4／5，使用者 2026-12-02 裁決；補充第 13 點）：上下架改回 `FOR UPDATE` 後，結帳（`controllers/checkout.js`）逐筆 INSERT `order_item` 的 FK 檢查會依 `cart_item_id` 順序對各 `tour` 取 KEY SHARE，與依 `tour_id` 取 `FOR UPDATE` 的多筆上下架順序相反，會成環（40P01，已重現）。決定：結帳在建單交易內、讀行程狀態與 INSERT 之前，加 `SELECT tour_id FROM tour WHERE tour_id = ANY($1) ORDER BY tour_id FOR KEY SHARE`（`$1` 為購物車內不重複的 `tour_id`），fix round 4 把預鎖放在取消舊單之前，結帳變成持有 `tour` 再等 `orders`，與加入購物車、notify 結算、多筆上下架可組成四方環（推論，見 `docs/lock-order.md` §15）；fix round 5 把預鎖移到 `cancelPendingOrders` 之後，取鎖順序定為 `user` → `orders` → `tour`（KEY SHARE，依 id），結帳在預鎖之後不再請求 `orders` 等其他交易表的鎖（`docs/lock-order.md` §15「`tour` 取鎖路徑清單」第 2 列）。`tour` 不是所有路徑的終端鎖：取得 `tour` 之後還可能等什麼，每條路徑以該清單最後一欄為準（第 6、8、9 列另有例外）。結帳的 `lines` 另加 `ci.tour_id = ANY(預鎖陣列)`，只建預鎖過的行程，預鎖後才加入購物車的行程留在購物車。Task 16 的多筆刪除同樣受惠。**對外行為（照實描述）**：下架與結帳競爭時，舊版（沒有預鎖）可能在下架之後照樣建單，是一個 TOCTOU；新版結帳等上下架提交後讀到新狀態，回既有的 409 `購物車中有已下架或已過出發日的項目，請移除後再結帳`，沒有建單，等於修正了這個競爭。其餘情境不變：空購物車仍 400、已下架或過期仍 409，且失敗時整筆 ROLLBACK，連同取消舊單一併回滾。細節見 `docs/lock-order.md` §1、§15。

15. **編輯商品的補充行為**（Task 15；補充 §6.2）：(a) 營業時間格式：`week` 只能是 Monday 到 Sunday 七個完整英文名（與現有 DB 和 seed 一致；`open_times` 是物件，key 順序沒有語意，不需要依日曆排序）；`business_hours` 為一段或多段補零的 `HH:MM~HH:MM`，多段以 `, ` 串接，`00:00` 可當結束時間（跨午夜），不符回 400；補零後同一天內的文字排序等於時間順序。同一天可以存成多列，也可以存成一列逗號字串，兩種表示並存；PATCH 一律依送入的內容整份取代。新增商品（POST）共用同一個 `restaurantBusinessSchema`，一併套用。(b) 天數規則（使用者 2026-12-02 裁決；POST 與 PATCH 不對稱，是刻意的）：編輯時 travel 的 `product_days` 至少 1，food／hotel／spot 可以是 0（seed 的 food／hotel／spot 行程 `days` 為 0，編輯要能把詳情原封不動存回）；新增（POST）維持所有類別至少 1。(c) 編輯時 `product_restaurant` 的 `business_hours_list` 與 `menu_items` 必填（整份取代，沒帶不代表保留，缺任一個回 400）；對應 item 的子物件（`product_detail`、`product_restaurant`、`product_hotel`）整個沒帶時回 200，只更新 `tour`，子表內容不變；`product_hotel.rooms` 選填，沒帶時房型不變（編輯不刪除房型）。(d) 上下架的 `tour_status` 不再接受空字串（原本通過驗證、寫入 SMALLINT 時回 500，現在 400）；列表篩選的 `status=""` 仍代表不篩選。(e) 編輯在 `tour` 之後會為自己的子表列排隊，取鎖順序與無環論證見 `docs/lock-order.md` §15 例外 3；第 14 點的「`tour` 成為終端鎖」只針對結帳預鎖與交易表。(f) 同一間飯店的房型名稱不可重複（使用者 2026-12-02 裁決，fix round 1）：只在程式層檢查，不加資料庫約束；編輯時新增的房型不可與同飯店既有房型同名，同一次請求內新增的幾個房型彼此也不可同名，違反回 400 `房型名稱不可重複`，整筆回滾。名稱比對規則：字串完全相等、區分大小寫、不去空白，與 `hotel_booking` 的 `oi.room_type = 房型` 比對方式一致；只比同一間飯店，不同飯店的房型可以同名。檢查在已持有該 `tour` 鎖的交易內做（為什麼不會與其他寫入競爭見 `docs/lock-order.md` §15 例外 3）。新增商品（POST）一次送兩筆同名房型目前不檢查，列為觀察。(g) 價格與字串長度驗證（新增與編輯共用同一份規則，fix round 1）：`product_price` 限整數（對應 `tour.price` INTEGER；`restaurant_menu.price` 是 double precision，維持可含小數）；字串長度上限依 `V1__tripeasy_sql.sql` 的欄位長度：`country`、`region` 100，`google_map_url`、`calendar_url`、`feature_desc1`～`3`、`website_url`、菜名、房型圖片說明各 255，房型名稱上限 100（`hotel_room.title` 是 VARCHAR(255)，但 `cart_item.room_type`、`order_item.room_type` 是 VARCHAR(100)，名稱超過 100 加入購物車會回 500；POST 與 PATCH 共用）（`product_name`、`slogan`、`img1_desc`～`6_desc` 原本就限 255）；違反回 400，訊息為中文、不帶參數名（編輯的訊息納入 `tests/test_validator_sweep.py`；新增沿用 `post_Product` 逐項串接驗證訊息的既有做法，既有訊息仍帶參數名，只有新規則的訊息不帶）。(h) 整數上限（fix round 1，使用者裁決：輸入通過驗證卻在 DB 回 500 的問題，編輯與新增一起補）：`product_price`、`product_days`、`reservation_limit`、房型 `capacity`、`room_count`（INTEGER）上限 2147483647；`product_preference1`～`3`（SMALLINT）下限 1（業務下限，seed 實際值在 1 至 7 之間）、上限 32767，低於下限與超過上限都回 400，其餘有上限的欄位超過上限同樣回 400；訊息一律為中文、不帶參數名。`restaurant_menu.price` 是 double precision，不限整數、不加上限。
