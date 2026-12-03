# TripEasy 交易上鎖順序

核對基準：backend `1dfe631`（`phase-6a` 分支 HEAD，`git -C backend rev-parse --short HEAD`；P6a Task 20 全面重核）。下列 `file:line` 皆為該 commit 的行號，路徑相對於 `backend/src/`，整份文件統一以此為準（P6a 各 Task 寫入時所標的較早 commit 已全部改以 `1dfe631` 的行號重寫，不再各節各標基準）。逐條核對清單與產生方式：`docs/reports/evidence/phase-6a/task-20-lock-order-line-check.txt`。引用「已不存在的舊程式」的敘述（例如 fix round 4 預鎖放在取消舊單之前）不是行號引用，文中以敘述表達，不附行號。

## 規範順序（P4 計畫 GC14，具約束力）

`user (FOR NO KEY UPDATE, checkout only)` → `orders (FOR UPDATE)` → `payment (FOR UPDATE)` → `orders/order_item` → `user_coupon` / `point_record` → `user_level` → `cart (FOR UPDATE)` → `cart_item` → `tour (交易表中最後一個：checkout 預鎖為 FOR KEY SHARE，依 tour_id；上下架／編輯／刪除為 FOR UPDATE，同樣依 tour_id)` → `tour 自己的子表列鎖 (tour_detail；restaurant → restaurant_business、restaurant_menu；hotel → hotel_room；排在 tour 之後，取鎖路徑見 §15 清單第 8 列與例外 3；`favorite`、`notification` 的列：刪除路徑在持有 tour 之後 DELETE 它們，見 §15 清單第 9 列與例外 2)`

**`tour` 在交易表（`user` 到 `cart_item`）的規範順序中排最後；`tour` 自己的子表列鎖排在 `tour` 之後。** 取得 `tour` 的鎖（明確的 `FOR UPDATE`／`FOR KEY SHARE`，或子表 INSERT 的 FK 檢查隱含的 KEY SHARE）之後還可能等什麼，只在 §15「`tour` 取鎖路徑清單」逐路徑記錄，本檔其他位置不重述。結帳（`controllers/checkout.js`）因此把預鎖放在 `cancelPendingOrders` 之後，取鎖順序是 `user → orders → tour`；加入購物車（`cart → cart_item → tour`，`controllers/cart.js:31`、`:41`、`:53`）本來就符合。

Task 16 已把刪除改成交易式（`ORDER BY tour_id FOR UPDATE`），§15 清單第 9 列與例外 2 已整段重寫，例外 3 已重核。細節與四方環的歷史見 §15。

任何碰 `cart_item` 的交易必須先 `FOR UPDATE` 鎖其所屬 `cart`。

### 已知例外

**例外 A**：本交易已 `FOR UPDATE` 的那張 `orders` 列，以及該訂單的 `order_item`，寫入時機不受上述順序限制（即使前面已鎖了 `user_coupon`／`point_record`／`user_level`）。無環的理由：`orders` 列已被本交易鎖住，再 UPDATE 不會等鎖；`order_item` 的寫入者（取消、逾時、結算、退款、preview）都會先對該訂單的 `orders` 取 `FOR UPDATE`（取消舊單是走 `cancelPendingOrders`，`utils/trade.js:225-231`，不是 `lockOrder`），所以持有本訂單鎖的交易不可能被別人擋在 `order_item` 上。

例外 A 實際出現的位置：
- `controllers/checkout.js:215`（`orders` UPDATE）、`:219`（`setOrderStatus`，`orders`／`order_item`）：前面可能已經過 `reserveDiscount` 的 `user_coupon`／`user_level` 鎖
- `utils/trade.js:342`：`reserveDiscount` 結尾 `orders` UPDATE，前面已鎖 `user_coupon`（coupon 路徑，`:303`）或 `user_level`（point 路徑，`:314`）
- `controllers/discounts.js:127`：取消折扣先 `releaseReservations`（`:126`，`point_record`／`user_coupon`）再 UPDATE `orders`
- `utils/trade.js:219`（`expireIfOverdue`）、`:235`（`cancelPendingOrders`）：`releaseReservations` 之後呼叫 `clearOrderDiscount`（`:119-124`），UPDATE 本交易已 `FOR UPDATE` 的那張 `orders`（清空 `discount_type`／`discount_price`）；前面已動 `point_record`／`user_coupon`
- `utils/trade.js:463-465`（`cancelOrder`，§14）：`setOrderStatus` → `releaseReservations`（`:464`，先動 `point_record`／`user_coupon`）→ `clearOrderDiscount`（`:465`）；`orders` 列已被 `:454` 的 `lockOrder` 鎖住

**例外 B（GC14 原有）**：`reserveDiscount` 的點數路徑先鎖 `user_level`，再碰本訂單的 `point_record`／`user_coupon`。因子資料都限定在已鎖住的那張訂單，不構成循環。

### 共同前提

所有會改訂單狀態、保留或點數的路徑，都先 `lockOrder`（`utils/trade.js:21-30`，`SELECT ... FROM orders WHERE order_id = $1 FOR UPDATE`）。一張訂單的子列（`order_item`、該訂單的 `user_coupon`／`point_record`）因此只會被持有該訂單鎖的交易修改。下列各節的「無環」判斷都建立在這個前提上。以「誰會取得鎖」為準，前提有兩條例外：
1. 訂單 B 的 preview 會對「被訂單 A 保留的券」取 `FOR UPDATE`（`utils/trade.js:303`），隨後在 `utils/trade.js:266-268` 回 409 並 rollback。B 取得的是 A 的子列鎖。無環：B 持有的只有 B 自己的 `orders` 與這張券，A 的任何路徑在持有 A 的 `orders` 之後取的是自己的券，不會等 B 的列；B 也在拿到券之後就結束。
2. 解除優惠券綁定（P6a Task 7，`controllers/admin.js:293-329`，§13）先對一列 `user_coupon` `FOR UPDATE`（`:302-305`），取得後依 `status`／`order_id` 判斷，只在未使用、未保留時 DELETE 同一列，不鎖 `orders`。無環：它只取這一個鎖，取得後不再等其他鎖，不可能在環上；它等的是 `reserveDiscount`（`utils/trade.js:303`）等路徑持有的券列鎖，而那些路徑都是持有本訂單 `orders` 鎖之後才取券列，不會反過來等解除綁定。因此不會刪掉被保留或已使用的券（P6a 前是單一 `DELETE`，可刪掉被保留的券，已知限制，現已移除）。

## 各路徑

### 1. checkout 建單：`POST /checkout/order/:cart_id`

`controllers/checkout.js:19-122`（P6a Task 14 fix round 5 把預鎖移到取消舊單之後）

| 順序 | 表 | 鎖 | 位置 |
|---|---|---|---|
| 1 | `user` | `FOR NO KEY UPDATE` | `controllers/checkout.js:29` |
| 2 | `cart` | 無（一般讀取，確認擁有者） | `controllers/checkout.js:31-34` |
| 3 | `orders`（該會員所有 -1／0 訂單，`ORDER BY created_at`） | `FOR UPDATE` | `utils/trade.js:229`（`cancelPendingOrders`，呼叫處 `controllers/checkout.js:43`） |
| 4 | `orders`／`order_item` | UPDATE（取消） | `utils/trade.js:233` → `setOrderStatus` `:126-135` |
| 5 | `point_record`、`user_coupon` | DELETE／UPDATE（釋放保留） | `utils/trade.js:234` → `releaseReservations` `:106-116` |
| 5a | `orders` | UPDATE（清空 `discount_type`／`discount_price`；例外 A，該列已在步驟 3 鎖住） | `utils/trade.js:235` → `clearOrderDiscount` `:119-124` |
| 6 | `cart_item` | 無（一般讀取，取不重複的 `tour_id`） | `controllers/checkout.js:45-48` |
| 7 | `tour`（上述 `tour_id`，`ORDER BY tour_id`，一趟） | `FOR KEY SHARE`，持有到 COMMIT | `controllers/checkout.js:50-53`（SQL 在 `:51`） |
| 8 | `cart_item`、`tour_base` | 無（一般讀取；`WHERE ci.tour_id = ANY($3)`，只讀預鎖過的行程；空 → 400、`stale` → 409） | `controllers/checkout.js:55-66`（`ANY` 條件在 `:63`；400 在 `:67`、409 在 `:69-71`） |
| 9 | `orders`、`order_item` | INSERT（新單；`order_item` 的 FK 檢查對 `tour` 取 KEY SHARE，等待情形見 §15 清單第 2、4 列） | `controllers/checkout.js:75`（`orders`）、`:83`（`order_item`） |

取鎖順序：`user` → `orders` → `tour`；步驟 7 取得 `tour` 之後還可能等什麼，見 §15「`tour` 取鎖路徑清單」第 2 列。交易 COMMIT（`:99`）時才一起釋放。

為什麼預鎖在 `cancelPendingOrders` 之後（fix round 5）：fix round 4 把預鎖放在 `cancelPendingOrders` 之前，結帳變成「持有 `tour` 的 KEY SHARE，再去等 `orders`」，多了一條 `tour → orders` 的等待邊，可以和另外三條路徑組成四方環（見 §15）。現在預鎖在 `cancelPendingOrders` 之後（`:43` → `:50-53`）；取得 `tour` 之後的等待見 §15「`tour` 取鎖路徑清單」第 2 列。

為什麼要預鎖：`order_item` 逐筆 INSERT 的 FK 檢查會對每個 `tour` 取 KEY SHARE 並持有到 COMMIT，而逐筆順序是 `cart_item_id`（隨機 uuid，不是 `tour_id` 順序）；多筆上下架（`controllers/product.js:1415`）依 `tour_id` 取 `FOR UPDATE`，兩邊順序相反會成環（40P01，已重現）。所以結帳在建單前依 `tour_id` 遞增一次取完 KEY SHARE，與上下架（以及 Task 16 的多筆刪除）同序，`tour` 與 `tour` 之間不會反向。

預鎖之後才讀 `tour_base` 的原因：「下架或過期」的判斷（`stale`，`:55-66`）在鎖之後讀，上下架先到時，結帳等到它提交，看到新狀態而回 409。**對外行為（照實描述）**：下架與結帳競爭時，舊版（P6a 之前、fix round 4 之前）讀 `tour_base` 沒有鎖，可能在下架之後照樣建單（TOCTOU）；現在回 409 `購物車中有已下架或已過出發日的項目，請移除後再結帳`，等於修正了這個競爭。其餘情境不變：空購物車仍 400、已下架或過期仍 409；這兩個檢查在 `cancelPendingOrders` 之後才做，失敗時整筆 ROLLBACK（`:112`），前面取消舊單的 UPDATE 與釋放保留一併回滾，對外沒有可見的差異（取消舊單與 400／409 同在一個交易內）。

只建預鎖過的行程：步驟 8 的 `lines` 限制在 `ci.tour_id = ANY($3)`（`$3` 與預鎖同一個陣列，`:49` 的 `lockedTourIds`，`:65` 傳入），所以預鎖集合之外的行程（預鎖讀完 `tour_id` 之後才加入購物車、`tour_id` 不在集合內的行程）不會進這張訂單；同一個 `tour` 在預鎖之後才新增的其他出發日品項，`tour_id` 在集合內，仍會進這張訂單、也不會在沒有鎖的情況下取 KEY SHARE（關閉原本的「加入購物車視窗」）。預鎖集合之外的行程留在購物車（同一 `tour` 之後新增的出發日品項則進訂單，見上）：付款成功的 `settlePaidOrder` 只刪除與訂單項目同行程、同出發日、同房型的 `cart_item`（`utils/trade.js:385-393`），其餘保留。加入購物車不會被結帳擋住（結帳不鎖 `cart`／`cart_item`），測試 `tests/test_checkout_tour_lock.py::test_checkout_only_orders_prelocked_tours_when_cart_gains_item_meanwhile` 實測結帳卡在預鎖時加入成功（201）。

鎖到的列數少於 id 數（行程被刪）：不檢查列數、不改行為。`cart_item.tour_id` 有外鍵指向 `tour`，購物車仍引用時行程刪不掉；只有同一會員在 `:45-48` 之後自己移除該項目、且行程隨即被刪時才會少鎖一列，那一筆在 `lines` 內被 `tour_base` 的 JOIN 排除（讀碼推定，未另寫測試）。

註：步驟 6、8 對 `cart_item` 只做不加鎖的讀取（MVCC），不持有任何列鎖，所以不會參與死結；它不遵守「碰 `cart_item` 先鎖 `cart`」的字面規則，但也不會造成順序反向。建單快照可能與併發的購物車編輯有落差：步驟 8 只取預鎖過的行程，其餘留在購物車；同一行程的數量、日期被併發修改仍可能與訂單不同，已列為已知限制。

### 2. preview：`PATCH /checkout/preview/:order_id`

`controllers/checkout.js:167-247`（含 `reserveDiscount`，見第 4 節）

1. `orders` `FOR UPDATE`：`controllers/checkout.js:180` → `utils/trade.js:21-30`
2. `expireIfOverdue`（見第 7 節）：`controllers/checkout.js:182`
3. 無鎖讀取：`paymentInProgress`（`:191`，`utils/trade.js:175-182`）、`reservationMatches`（`:195`，`utils/trade.js:186-207`，讀 `user_coupon`／`point_record`，付款進行中放行「同折扣」用）、`evaluateDiscount`（`:205`，`utils/trade.js:242-293`）
4. 非付款進行中時：`reserveDiscount`（`controllers/checkout.js:212`）
5. `orders` UPDATE：`controllers/checkout.js:215`；`orders`／`order_item` UPDATE：`setOrderStatus` `controllers/checkout.js:219`

### 3. 試算折扣、取消折扣、結帳摘要

三者都只持有 `orders` 鎖，且鎖到 COMMIT（即使不寫入，也會與 notify、付款互相序列化）。

**試算折扣** `POST /trade/discounts/:order_id`：`controllers/discounts.js:25-101`
- `orders` `FOR UPDATE`：`controllers/discounts.js:36`
- `expireIfOverdue`：`:38`
- `evaluateDiscount` 與 `user_level` 餘額讀取皆無鎖：`:47`、`:69`；不寫保留

**取消折扣** `GET /trade/discounts/:order_id`：`controllers/discounts.js:104-154`
- `orders` `FOR UPDATE`：`controllers/discounts.js:113`
- `expireIfOverdue`：`:115`；`paymentInProgress`：`:122`（付款進行中回 409）
- `releaseReservations`（`point_record` → `user_coupon`）：`:126`
- `orders` UPDATE：`:127`

**結帳摘要** `GET /checkout/summary/:order_id`：`controllers/checkout.js:250-342`
- `orders` `FOR UPDATE`：`controllers/checkout.js:260`，持有到 `:282` COMMIT
- `expireIfOverdue`：`:262`；其餘皆為讀取

### 4. reserveDiscount

`utils/trade.js:297-346`，呼叫端必須已 `lockOrder`。

- coupon 路徑：`user_coupon` `FOR UPDATE`（`:303`）→ 重新 `evaluateDiscount`（`:306`）→ `releaseReservations`（`:325`；`point_record` DELETE `:108`、`user_coupon` UPDATE `:111`）→ `user_coupon` UPDATE（`:328`）→ `orders` UPDATE（`:342`）
- point 路徑（例外 B）：`user_level` `FOR UPDATE`，`ORDER BY level_id` 鎖該會員所有列（`:314`）→ 重新 `evaluateDiscount`（`:317`）→ `releaseReservations`（`:325`）→ `point_record` INSERT（`:335`）→ `orders` UPDATE（`:342`）
- 為什麼無環：point 路徑持有 `user_level` 時，除了本訂單的子列（只有持有本訂單 `orders` 鎖的交易能動），唯一可能等的是 `point_record` INSERT（`:335`）的外鍵檢查對 `user` 取的 KEY SHARE，它可能在等 Google 登入（`controllers/userinfo.js:159`）；Google 登入對交易表只 INSERT 新列（含 `point_record`），不等交易表既有列的鎖，所以不成環。另一張訂單的 `settlePaidOrder`／`refundOrder` 持有的是它自己訂單的子列，等的是 `user_level`，不會反過來等本訂單的子列。多列 `user_level` 鎖定一律 `ORDER BY level_id`，兩個 point 路徑之間順序一致。

### 5. 發起付款：`POST /newebpay/payment`

`controllers/newebpay.js:25-110`

1. `orders` `FOR UPDATE`：`controllers/newebpay.js:34`
2. `expireIfOverdue`：`:36`；`pastOrderDeadline`：`:45`
3. 無鎖讀取：`computePayable`（`:49`）、`order_item`／`tour` 標題（`:50`）、`user` email（`:58`）
4. `payment` INSERT：`:61`（新列，不需先鎖）

### 6. notify

`controllers/newebpay.js:113-213`（驗簽、解密在 `:117-128`，尚未開交易）

共同開頭：
1. `payment` 以 `merchant_order_no` 查 `order_id`：`controllers/newebpay.js:136`（不加鎖，只為了知道要鎖哪張訂單）
2. `orders` `FOR UPDATE`：`:147`
3. `payment` `FOR UPDATE`：`:150`
4. `payment_status = 1` 已處理：COMMIT 回 200（`:154`）

分支：
- 訂單不是 0（逾時、取消等）：只 UPDATE `payment`（`:166`），COMMIT
- 金額不符：只 UPDATE `payment`（`:177`），COMMIT 回 400
- **失敗通知**（訂單為 0、金額相符）：只 UPDATE `payment`（`:188`），訂單維持原狀
- **成功通知**（訂單為 0、金額相符）：UPDATE `payment`（`:194`）→ `settlePaidOrder`（`:201`，`utils/trade.js:350-402`）：
  1. `orders`／`order_item` UPDATE（`setOrderStatus`，`utils/trade.js:355`）
  2. `user_coupon` UPDATE（`:357`）
  3. `point_record` UPDATE（`:362`）、INSERT（`:371`）
  4. `user_level` UPDATE（`:376`；`travel_point` 在 `user_level`，不在 `user`；`point_record` INSERT 對 `user` 只取 FK 的 KEY SHARE，與 checkout 的 `NO KEY UPDATE` 相容，但會被 Google 登入的 `FOR UPDATE`（`controllers/userinfo.js:159`）擋住，見第 10 節）
  5. `cart` `FOR UPDATE`，該會員所有列 `ORDER BY cart_id`（`:384`）
  6. `cart_item` DELETE（`:385-393`）
  7. `cart` UPDATE（重算總額，`:394-399`）

### 7. 逾時轉換：expireIfOverdue

`utils/trade.js:210-221`。目前沒有排程，逾時只在請求碰到訂單時順手轉換（排程屬 P6）。（P5 Task 3：`paymentInProgress` 與 `pastOrderDeadline` 抽出 `paymentInProgressSql`、`orderDeadlineSql`、`orderTimeoutMinutes`，SQL 文字與參數不變，只讓會員端 `GET /user/orders*` 共用；該兩支讀取 API 不開交易、不加鎖、不寫入，不在本文件的上鎖路徑內；`trade.js` 因此在 `paymentInProgress` 之後的行號整體 +16。P5 Task 9：逾時（本節）與取消舊單（第 1 節步驟 5a）都會在 `releaseReservations` 之後清空訂單折扣欄位；因為已持有該訂單的 `orders` 鎖，屬例外 A，不新增鎖順序。）

呼叫端：preview（`controllers/checkout.js:182`）、結帳摘要（`:262`）、試算折扣（`controllers/discounts.js:38`）、取消折扣（`:115`）、發起付款（`controllers/newebpay.js:36`）。notify 不呼叫它。

呼叫前一律已 `lockOrder`。內部依序：`pastOrderDeadline`（讀，`:214`）→ `paymentInProgress`（讀，`:215`）→ `setOrderStatus` 轉 4（`orders`／`order_item` UPDATE，`:217`）→ `releaseReservations`（`point_record` DELETE、`user_coupon` UPDATE，`:218`）→ `clearOrderDiscount`（`orders` UPDATE 清空 `discount_type`／`discount_price`，`:219`，例外 A：本訂單的 `orders` 列已被 `lockOrder` 鎖住）。轉換後各呼叫端必須 COMMIT，否則會被回滾。

### 8. 退款 refundOrder

HTTP 入口 `controllers/admin.js:331-356`（BEGIN `:337`、COMMIT `:339`）；邏輯 `utils/trade.js:406-448`。

1. `orders` `FOR UPDATE`：`utils/trade.js:407`
2. `orders`／`order_item` UPDATE 轉 3：`:413`
3. `user_coupon` UPDATE（歸還券）：`:415`
4. `point_record` 讀取加總（`:420`）、INSERT 退款退回（`:429`）、INSERT 退款收回（`:435`）
5. `user_level` UPDATE：`:441`

退款不鎖 `payment`、不碰 `cart`／`cart_item`。與 notify 的順序（`orders` → ... → `user_level`）一致，所以退款與重複 notify 併發時，後到者在 `orders` 上等待。

### 9. 購物車

`controllers/cart.js`。三條寫入路徑都遵守「先鎖 `cart`，再碰 `cart_item`」，最後 `recalcCartTotal`（`:5-12`）UPDATE `cart`（已持有鎖）。

**新增** `POST`（`:15-87`）
1. INSERT `cart` `ON CONFLICT (user_id) DO NOTHING`（P5 V6 之後 `cart` 有 `UNIQUE(user_id)`）：`:26-29`；再 `cart` `FOR UPDATE`，以 `user_id` 找（一個會員至多一列，不需 `ORDER BY`）：`:30-33`
2. `cart_item` `FOR UPDATE`，以合併鍵（同 `tour_id`、`start_date`、`room_type`）找：`:37-43`
3. `cart_item` UPDATE 數量（`:47`）或 INSERT（`:52`）
4. `recalcCartTotal`：`:58`

**修改** `PATCH`（`:140-192`）
1. `cart` `FOR UPDATE OF c`，以 `cart_item_id` 連回所屬 cart：`:150-154`
2. `cart_item` `FOR UPDATE`：`:156-159`
3. `cart_item` UPDATE：`:160`
4. `recalcCartTotal`：`:166`

**刪除** `DELETE`（`:90-137`）
1. `cart` `FOR UPDATE OF c`，同上：`:99-103`
2. `cart_item` DELETE：`:105`
3. `recalcCartTotal`：`:111`

**加入購物車與刪除商品競爭時 23503 轉 404（P6a）**：刪除先鎖住 `tour`（§15 清單第 9 列）時，`cart_item` INSERT（`:53`）的 FK 檢查對 `tour` 取 KEY SHARE 而排隊；刪除提交後 INSERT 丟 23503（約束 `cart_item_tour_id_fkey`），`catch`（`:75`）先 `ROLLBACK`（`:76`，釋放已持有的 `cart` 列鎖），再回 404 `查無此旅遊項目`（`:78-80`），不是 500。其他 23503 約束（例如指向 `cart` 的）不轉換，仍走 500。反向（購物車先寫入、刪除後到）見 §15 清單第 9 列：刪除在 `tour` 的 `FOR UPDATE` 上等購物車提交，提交後看到 `cart_item` 回 409。測試：`tests/test_product_delete.py::test_delete_first_then_cart_is_404`、`::test_cart_first_then_delete_is_409`（決定性，見 §15）。

**列表** `GET`：不開交易、不加鎖。

註：P5 V6 起 `cart` 有 `UNIQUE(user_id)`，併發首次加入由 `ON CONFLICT DO NOTHING` 收斂成同一列（後到者在唯一索引上等待先到者提交），兩個請求再鎖同一個 cart，不會建出第二個。`settlePaidOrder` 仍以 `ORDER BY cart_id` 鎖該會員的 cart 列，現在至多一列，與新增路徑同列同序，無環。

### 10. 不在交易主線上、但碰到相關表的路徑

- `controllers/userinfo.js:159`：Google 登入 `user` `FOR UPDATE`（以 email）。它對交易表只 INSERT 新列（含 `point_record`），不等交易表既有列的鎖；但會擋住交易路徑因外鍵檢查（`point_record`、`payment`、`user_coupon`、`orders` 的 INSERT）對 `user` 取的 KEY SHARE，所以只是排隊、不成環。
- `controllers/userinfo.js:33`、`:39`、`:213`、`:217`：新會員建立時 INSERT `user_level`／`point_record`，是新列，不與交易競爭。（P5 Task 2：新會員 INSERT `user` 的 name 改為 `googleDisplayName(name, email)`，只換參數值，不新增鎖或查詢；`controllers/userinfo.js` 頂端多一行 require，行號整體 +1。）
- `controllers/userinfo.js:89`：`BEGIN` 開在 `client` 上，但後面的查詢都走 `pool.query`，各自自動提交，不碰交易表。其中 `:94-97` UPDATE `user`，取 `NO KEY UPDATE`，會與 checkout 的 `user` 鎖短暫排隊，不成環。
- `controllers/userProfile.js:52-58`（BEGIN `:52`，UPDATE `:54-57`）：UPDATE `user`，取 `NO KEY UPDATE`，會與 checkout 建單的 `user` 鎖互相排隊，但後續不取其他鎖，不成環。
- `controllers/product.js:628-632`（BEGIN `:632`）：交易只寫 tour 相關表，不碰交易表；取得 `tour` 之後的等待見 §15 清單第 7 列。
- `controllers/admin.js:293-329`：解除優惠券綁定（P6a Task 7）：`BEGIN` → 一列 `user_coupon` `FOR UPDATE` → 未使用且未保留才 DELETE → `COMMIT`，不鎖 `orders`；見 §13。（P6a 前是單一 `DELETE`，可刪掉被保留的券，已移除。）
- `controllers/coupon.js:209`（`post_admin_assigncoupon`）：管理員批次綁定券，INSERT `user_coupon ... ON CONFLICT DO NOTHING`，不開交易。
- `controllers/automation.js:74-78`（`patch_early_notifiSettings`）、`:126-139`（`patch_price_notifiSettings`）：通知設定寫入 `auto_setting`，是單一 `INSERT … ON CONFLICT (user_id) DO UPDATE` 語句、不開交易（P5 Task 6；V6 `auto_setting_user_id_key`）。只鎖該會員自己的那一列，併發首次寫入由唯一索引收斂成一列（後到者等先到者提交後走 UPDATE），不碰交易表，除了下一句說明的 INSERT 分支外鍵檢查（對 `user` 取 KEY SHARE）之外不再取其他鎖，所以不成環。`auto_setting.user_id` 有外鍵指向 `user`（V1），INSERT 分支（首次寫入、沒有衝突）的外鍵檢查會對 `user` 列取 KEY SHARE，所以會被 Google 登入的 `user` `FOR UPDATE`（`controllers/userinfo.js:159`）擋住，只是排隊、不成環（Google 登入取得 `user` 鎖後不再取其他鎖）；衝突走 UPDATE 分支時不改 `user_id`，不做外鍵檢查（讀碼與 Postgres 行為推定，未另寫測試）；與 checkout 的 `FOR NO KEY UPDATE` 相容。price-tracking 在寫入前另有兩個不加鎖的讀取（`auto_setting` 目前值、`tour` 上架地區），各自獨立自動提交。

### 11. 收藏新增與刪除

`controllers/collection.js`（P5 Task 7；V6 `favorite_user_tour_key UNIQUE (user_id, tour_id)`）。不開交易，每條語句各自自動提交。

**新增** `POST /info/:tour_id`
1. `findListedTour`（`utils/purchase.js`）：不加鎖的 `SELECT … FROM tour`，只讀：`controllers/collection.js:68`
2. `INSERT INTO favorite … ON CONFLICT (user_id, tour_id) DO NOTHING RETURNING favorite_id`：`controllers/collection.js:75-79`。單一語句，只取該會員這一組 `(user_id, tour_id)` 的唯一索引鍵鎖。
3. 若 DO NOTHING（沒有回傳列），不加鎖 `SELECT favorite_id … WHERE user_id = $1 AND tour_id = $2`：`controllers/collection.js:89-92`，回 200 並附原本的 `favorite_id`。SELECT 也查不到（代表那筆剛好被同時刪掉）時回到第 2 步，**最多 3 輪（首次加 2 次重試）**（`:74` 的 `attempt < 3` 迴圈），3 輪都查不到就丟錯，回 500。每一輪的 INSERT、SELECT 都是獨立、自動提交的語句，不會跨輪持有鎖，所以重試不會成環。

**刪除** `DELETE /info/:favorite_id`：單一 `DELETE … WHERE favorite_id = $1 AND user_id = $2 RETURNING favorite_id`（`controllers/collection.js:119-122`）。

**新增與刪除商品競爭時 23503 轉 404（P6a）**：刪除先鎖住 `tour`（§15 清單第 9 列）時，`favorite` INSERT（`controllers/collection.js:75-79`）的 FK 檢查對 `tour` 取 KEY SHARE 而排隊；刪除提交後 INSERT 丟 23503（約束 `favorite_tour_id_fkey`），`catch`（`:103`）回 404 `查無此旅遊項目`（`:105-107`），不是 500。單句自動提交，沒有交易可 ROLLBACK；3 輪重試的迴圈（`:74`）在這個錯誤上直接跳出，不重試。測試：`tests/test_product_delete.py::test_delete_first_then_favorite_is_404`（決定性，見 §15）。

**列表** `GET /info/all`：不開交易、不加鎖。

無環的理由：這幾條語句各只碰 `favorite` 一張表；`favorite` 不在規範順序的表裡，其他交易路徑也不會持有 `favorite` 的鎖再去等 `tour`／`user`。併發兩個請求同時新增同一行程時，後到者在唯一索引上等待先到者提交，提交後 DO NOTHING 並走第 3 步查出同一筆，不會撞約束回 500。INSERT 的外鍵檢查對 `user` 與 `tour` 兩個父列各取 KEY SHARE：`user` 這側只會被 `FOR UPDATE` 擋住（§10 的 Google 登入 `user` 鎖），checkout 的 `FOR NO KEY UPDATE` 不衝突；`tour` 這側，以及持有 `tour` 之後還可能等什麼，見 §15 清單第 6 列（例外 1）。測試：`tests/test_member_favorites.py::test_concurrent_favorite_same_tour_returns_same_id`（8 條執行緒，各自 session，只有 1 個 201、其餘 200、同一個 `favorite_id`、DB 1 列）。另有決定性測試 `tests/test_member_favorites.py::test_favorite_waits_on_uncommitted_insert_then_returns_same_id`（另一條連線 INSERT 同一組 `(user_id, tour_id)` 不提交，輪詢 `pg_stat_activity` 確認 POST 卡在鎖上，提交後回 200 與同一個 `favorite_id`）。

### 12. 換角色：`PATCH /admin/members/roles`

`controllers/admin.js` `patch_userPurview`（P6a Task 6 與 fix round 1）：單一交易，`BEGIN` `:87`、`changeRoles` `:88`、`COMMIT` `:89`；`TradeError` 時 `ROLLBACK` 並回其狀態碼。

1. 不取鎖的前置檢查：`userIds` 含操作者 → 400 `不能修改自己的角色`：`utils/roles.js:10`（middleware 已把 `user_ids` 轉成小寫標準 UUID 寫回 `req.body`，`middlewares/admin/index.js` `patchUserPurview`，所以字串比對不會被大小寫、大括號、無連字號繞過）。
2. 一趟鎖：`SELECT user_id, role FROM "user" WHERE role = 'admin' OR user_id = ANY($1) ORDER BY user_id FOR NO KEY UPDATE`：`utils/roles.js:13-18`。鎖住**所有 admin 列與全部目標列**，依 `user_id` 遞增（`LockRows` 在 `Sort` 之上，依排序後順序取鎖）。鎖後明確檢查操作者那一列存在且 `role = 'admin'`，否則 403 `您沒有權限進行此操作`（`:19-23`）。
3. `UPDATE "user" SET role = $1, updated_at = now() WHERE user_id = ANY($2) RETURNING …`：`utils/roles.js:25-29`，只更新步驟 2 已鎖住的列。

為什麼無環，建立在兩件可查證的事：
- **換角色在一趟內以遞增 `user_id` 鎖完它會碰的所有 `user` 列**，之後只 UPDATE 已鎖的列，不再取新的 `user` 鎖。兩個換角色請求的鎖集合可能不同（admin 快照與目標不同），但各自都依全域遞增順序取鎖，且目標與 admin 在同一趟、同一個遞增順序內，不會出現「我持有較大 id、等較小 id」的反向（舊版先鎖 admin 再 UPDATE 目標會在三方交錯時成環，已排除）。
- **其他路徑對 `user` 最多只鎖一列，或只取 KEY SHARE**。`grep -rnE "FOR UPDATE|FOR NO KEY UPDATE|FOR SHARE|FOR KEY SHARE" backend/src` 在 `user` 上的結果只有：`controllers/userinfo.js:159`（Google 登入，依 email 一列 `FOR UPDATE`）、`controllers/checkout.js:29`（一列 `FOR NO KEY UPDATE`）、`utils/roles.js:16`（本節）；其餘結果都在 `cart`、`cart_item`、`orders`、`payment`、`user_coupon`、`user_level` 等其他表（對照上文各節，沒有再鎖別的 `user` 列）。在 `user` 上沒有 `FOR SHARE`／`FOR KEY SHARE`（`controllers/checkout.js:51` 對 `tour` 取 `FOR KEY SHARE`，不在 `user` 上）。語句層級的隱含鎖：`UPDATE "user" … WHERE user_id = $n` 都是單列（`controllers/userinfo.js:95`、`:176`、`:190`；`controllers/userProfile.js:55`；`middlewares/userinfo/index.js:122`、`:316`、`:394`），不改鍵欄位，取 `FOR NO KEY UPDATE` 等級的列鎖。FK 檢查取 KEY SHARE：包含 `controllers/coupon.js:209-214` 的多列 `INSERT INTO user_coupon`（依傳入順序對多個 `user` 列取 KEY SHARE），但 KEY SHARE 與 `FOR NO KEY UPDATE` 相容，所以不會與換角色互卡（`FOR UPDATE` 會，所以換角色用 `FOR NO KEY UPDATE`，同 P4 checkout）。**例外：** 只有 Google 登入（`:159`）的 `FOR UPDATE` 會與換角色互相排隊，但它只鎖一列、取得後只更新同一列與新增子資料，不會再等別的 `user` 列，所以只排隊、不成環。

沒有「只剩一位 admin」的 409 分支：操作者在鎖內仍是 admin 且不能改自己，結束時至少保留操作者本人。互相降級（A 降 B、B 降 A）時先取得鎖的請求成功，後到者取得鎖後重新讀到自己已被降級而回 403。

測試：`tests/test_admin_members.py::test_demoted_operator_blocked_inside_lock_is_403`（決定性：holder 鎖住所有 admin 列，請求卡住，holder 降級操作者後提交，回 403）、`::test_mutual_demotion_one_200_one_403`（8 輪 Barrier）、`::test_demoted_operator_sequential_is_403`、`::test_role_change_does_not_conflict_with_key_share_lock`（holder 對 admin 列取 KEY SHARE 不放，換角色仍回 200）、`::test_target_is_locked_in_same_ordered_pass`（holder 鎖較大 id 的 admin 列，請求卡住時較小 id 的目標列已被同一趟鎖住，`NOWAIT` 拿不到）。

### 13. 解除優惠券綁定：`DELETE /admin/members/:user_id/coupons/unbind`

`controllers/admin.js` `delete_user_couponAssign`（P6a Task 7）：單一交易，`BEGIN` `:300`、`COMMIT` `:319`；不符條件時 `ROLLBACK` 並回應，例外時 `ROLLBACK` 後交給錯誤處理（`:321-328`）。

1. middleware（`middlewares/admin/index.js` `delete_userCoupon`）的存在檢查是不加鎖的前置讀取，查無回 404 `查無此優惠卷綁定`。
2. `SELECT user_coupon_id, status, order_id FROM "user_coupon" WHERE user_id = $1 AND coupon_id = $2 FOR UPDATE`：`:302-306`。`(user_id, coupon_id)` 有唯一約束（V1 `UNIQUE (user_id, coupon_id)`），至多鎖一列。查無（middleware 檢查之後被併發刪除）→ `ROLLBACK`、404 `查無此優惠卷綁定`（`:307-310`）。
3. 鎖定後才判斷：`status !== 0` 或 `order_id !== null` → `ROLLBACK`、409 `只能解除未使用的優惠券`（`:312-315`）。`status` 為 -1（保留中）或 1（已使用）都擋下；`order_id` 條件是防禦性檢查（系統內 `status = 0` 時 `order_id` 一律為 NULL：`releaseReservations`〔`utils/trade.js:112`〕與 `refundOrder`〔`:416`，沒有 `status` 條件，WHERE `order_id`〕都把兩欄一起還原），有獨立測試 `test_unbind_unused_status_with_order_id_is_409`。
4. `DELETE FROM "user_coupon" WHERE user_coupon_id = $1`（`:316-318`）：只刪步驟 2 已鎖的那一列，之後 `COMMIT`。

為什麼無環，建立在 grep 結果上：`grep -rnE "FOR UPDATE|FOR NO KEY UPDATE|FOR SHARE|FOR KEY SHARE" backend/src` 對 `user_coupon` 的**明確語句**上鎖只有兩處：`utils/trade.js:303`（`reserveDiscount`，已持有本訂單 `orders` 鎖）與本節 `admin.js:304`；沒有任何明確的 `FOR SHARE`／`FOR KEY SHARE` 語句。其他碰 `user_coupon` 的語句：
- UPDATE 的隱含列鎖，全部在已持有該訂單 `orders` `FOR UPDATE` 之後：`reserveDiscount` 把券設為 `status = -1`、綁 `order_id`（`utils/trade.js:329`，在 `:303` 的鎖之後）、`releaseReservations`（`:112`）、`settlePaidOrder`（`:358`）、`refundOrder` 歸還券（`:416`，WHERE `order_id`、無 `status` 條件）。
- `controllers/coupon.js:209` 的 `INSERT … ON CONFLICT DO NOTHING`：不鎖既有列，只會在唯一索引上等待另一個未提交的同鍵 INSERT。
- `controllers/coupon.js:168`（`delete_admin_coupon`，`DELETE FROM coupon`）：刪父列時 FK 的 RI 檢查會對 `user_coupon` 中參照這張券的列取隱含的 `FOR KEY SHARE`，所以會與解除綁定的 `FOR UPDATE` 互相排隊，但不成環：解除綁定刪的是子列，不需鎖 `coupon`；無環的理由在解除綁定這一側：它取得券列鎖之後不再等任何其他鎖（見上），所以刪券方等它只會單向等待。等到之後的結果（解除綁定已刪掉該列就沒有參照可擋，否則以 FK 違反 23503 結束）是讀碼推定，沒有測試；`delete_admin_coupon` 的 `catch` 目前把錯誤交給 `next(error)`（`controllers/coupon.js:185-189`，回 500），屬 P6b 範圍。
- 沒有任何表以外鍵指向 `user_coupon`（`grep` migrations 無 `REFERENCES "user_coupon"`），DELETE 這一列不需對其他表取鎖；`user_coupon.order_id` 外鍵指向 `orders` 只在 INSERT／UPDATE `order_id` 時取 `orders` 的 KEY SHARE，解除綁定只 SELECT FOR UPDATE 與 DELETE 該列，不碰 `orders`。

- 解除綁定在取得券列鎖之前不持有任何鎖，取得後不再等任何其他鎖，所以它不可能在等待環上。
- `reserveDiscount` 的順序是 `orders` → `user_coupon`（規範順序），解除綁定只有 `user_coupon`，不會反向等待 `orders`。
- 競爭：解除綁定先到，保留者的 `FOR UPDATE`（`utils/trade.js:303`）等它；它 COMMIT 後該列消失，`reserveDiscount` 的 `:303` 等到後取得 0 列（該語句不檢查列數），接著 `:306` 的 `evaluateDiscount` 在 `utils/trade.js:263` 丟 `TradeError(404, '查無此優惠卷')`，preview 的 catch（`controllers/checkout.js:238`）以 `TradeError` 回 404，不是 500，也不會保留到已刪除的券。保留者先到：解除綁定在 `FOR UPDATE` 等保留者 COMMIT，之後讀到 `status = -1` 回 409，列仍在。（沒有加鎖就判斷的版本，會先讀到未使用、再去 DELETE 時被擋、放行後直接刪掉保留中的券。）
- 例外：無。

測試：`tests/test_admin_members.py::test_unbind_waits_for_reservation_then_409`（決定性：holder 把該列改成 `status = -1` 並綁 `order_id` 但不提交，請求卡在鎖上，holder 提交後回 409、列仍在；拿掉 `FOR UPDATE` 必紅，證據 `docs/reports/evidence/phase-6a/task-7-mutation.txt`）、`::test_unbind_row_deleted_while_waiting_is_404`（決定性：holder 刪掉該列不提交，請求卡在 `FOR UPDATE`，放行後鎖內 404；拿掉 404 分支回 500）、`::test_unbind_unused_status_with_order_id_is_409`（`order_id` 條件）、`::test_unbind_reserved_coupon_is_409`、`::test_unbind_used_coupon_is_409`、`::test_unbind_unused_coupon_ok`。

### 14. 取消訂單：`POST /user/orders/:order_id/cancel`、`POST /admin/orders/:order_id/cancel`

P6a Task 12。兩支路由共用 `cancelOrder`（`utils/trade.js:453-467`）：會員端傳 `req.user.id`（`controllers/orders.js:115`，`BEGIN` `:120`、`cancelOrder` `:121`、`COMMIT` `:123`），後台端傳 `null`（`controllers/admin.js:359`，`BEGIN` `:364`、`cancelOrder` `:365`、`COMMIT` `:367`）。兩支 controller 都在判斷 `result.expired` **之前**先 `COMMIT`，再回 409 `訂單已逾時`，所以 `expireIfOverdue` 的轉換（轉 4、釋放保留、清折扣）會持久化。middleware（`middlewares/orders/index.js:26`、`middlewares/admin/index.js:442`）只做 `orderIDSchema` 驗證，不碰 DB。

1. `orders` `FOR UPDATE`（規範第 2 位）：`lockOrder`，`utils/trade.js:454`（SQL 在 `:24`／`:26`）。會員端帶 `user_id` 條件，查無或非本人 → 404。
2. 鎖定後才判斷狀態：不是 -1／0 → 409 `只有待付款的訂單可以取消`（`:455-458`）。
3. `expireIfOverdue`（`:459`）：逾時且無付款進行中 → `setOrderStatus` 轉 4 → `releaseReservations` → `clearOrderDiscount`（`:217-219`，例外 A），回 `{ expired: true }`。
4. `paymentInProgress`（讀，`:460`）：409 `付款處理中，請稍後再試`。
5. 取消：`setOrderStatus` 轉 2（`orders`／`order_item` UPDATE，`:463`）→ `releaseReservations`（`point_record` DELETE、`user_coupon` UPDATE，`:464`）→ `clearOrderDiscount`（`orders` UPDATE，`:465`）。這三步是例外 A：本訂單的 `orders` 列已在步驟 1 鎖住，`point_record`／`user_coupon` 是該訂單的子列（共同前提）。

為什麼無環，建立在 grep 結果上：`git -C backend grep -nE "FOR UPDATE|FOR NO KEY UPDATE|FOR SHARE|FOR KEY SHARE" -- src`（HEAD `1dfe631`）共 28 個命中，其中 7 行是 `//` 行註解，排除後是 21 處明確上鎖語句；其中 5 處鎖 `tour`／`hotel_room`（`controllers/checkout.js:51`、`controllers/product.js:1255`、`:1356`、`:1415`、`:1461`，屬 §15，取消路徑不經過），其餘 16 處如下：`controllers/admin.js:304`（`user_coupon`，§13）、`controllers/cart.js:31`、`:41`、`:101`、`:152`、`:157`（`cart`／`cart_item`，§9）、`controllers/checkout.js:29`（`user`，`NO KEY UPDATE`）、`controllers/newebpay.js:150`（`payment`）、`controllers/userinfo.js:159`（`user`，Google 登入）、`utils/roles.js:16`（`user`，`NO KEY UPDATE`，§12）、`utils/trade.js:24`／`:26`（`orders`，`lockOrder`）、`:229`（`orders`，`cancelPendingOrders`）、`:303`（`user_coupon`）、`:314`（`user_level`）、`:384`（`cart`）。取消路徑只取其中的 `utils/trade.js:24`／`:26`（`orders`），取得之後不再取任何明確的鎖：

- 取消與另一個取消：兩者都在 `orders` 上排隊，後到者鎖到之後讀到 2 → 409，不會同時改子列。
- 取消與結帳摘要（`GET /checkout/summary/:order_id`，§3，`controllers/checkout.js:260` 取 `orders` `FOR UPDATE`、`:262` `expireIfOverdue`、持有到 `:282` COMMIT）：兩者第一個鎖都是同一張 `orders` 列，後者等前者；摘要只讀（逾時才寫，同樣是例外 A 的三步）。沒有第二個鎖，不成環。
- 取消與 preview／付款／notify／退款／取消折扣：同樣第一個鎖是 `orders`，且都在持有它之後才碰 `user_coupon`／`point_record`／`user_level`（§2、§5、§6、§8、§3）。取消只在持有 `orders` 之後做 `DELETE point_record`、`UPDATE user_coupon`、UPDATE `orders`／`order_item`，取消的這些寫入會單向等待另兩類持有者，見下一條。
- 取消在 `releaseReservations`（`utils/trade.js:464` 呼叫、函式本體 `:106-116`，其中 `:111-115` 是 `UPDATE user_coupon`）可能單向等待兩類已持有該 `user_coupon` 列的交易（`user_coupon` 的明確上鎖語句只有這兩處，見 §13 的 grep），兩類都不會回頭等取消方持有的 `orders` 或其子列，所以只會單向等待、不形成環：
  - `reserveDiscount`（`utils/trade.js:303`，只依 `user_id` + `coupon_id` 上 `FOR UPDATE`）：持有者事先已用 `lockOrder` 鎖住自己訂單的 `orders`；拿到該列之後只會讀取，保留衝突時回 409（`utils/trade.js:264-267`，`evaluateDiscount`）。
  - §13 解除綁定（`controllers/admin.js:304`）：它不鎖 `orders`。鎖到本單保留的列（`status = -1`）時，走 `controllers/admin.js:312-314` 的 ROLLBACK 並回 409；DELETE（`:316`）只會作用在 `status = 0` 且 `order_id` 為 NULL 的列。
- `cancelPendingOrders`（`utils/trade.js:229`，checkout 建單時）以 `ORDER BY created_at FOR UPDATE` 鎖該會員全部未付款訂單，已持有 `user` 的 `NO KEY UPDATE`（`controllers/checkout.js:29`）；取消路徑不取 `user` 鎖，且只鎖一張 `orders`，所以不會與它互等成環：兩者在 `orders` 上，最多一方等另一方 COMMIT。

付款成功通知打到已取消訂單：沿用 P4 §5.5 第 7 步（§6「訂單不是 0」分支），只記錄 `payment`、訂單維持原狀。既有測試涵蓋「訂單已被取消（狀態 2）」這個前提：`tests/test_trade_payment.py::test_success_after_cancel_is_recorded_only`、`::test_success_after_cancel_with_discount_is_recorded_only`、`::test_failure_notify_after_cancel_with_discount_is_recorded_only`（這三個以建新單取消舊單造出狀態 2，不是走本節的取消 API；手動取消後再收到通知由 `tests/test_order_cancel.py::test_cancel_after_attempt_deadline_then_notify_does_not_revive` 涵蓋（會員、後台各一；斷言取消後狀態為 2、保留已釋放、通知寫入記錄但訂單不復活））。

測試：`tests/test_order_cancel.py::test_cancel_waits_for_other_cancel_then_409`（決定性：holder 扮演先到的取消，持有 `orders` 列鎖並改成 2 不提交；請求以 `pg_stat_activity.query` 斷言卡在 `lockOrder` 的 `FOR UPDATE`，提交後回 409）、`::test_concurrent_cancel_once`（Barrier 兩個取消，`[200, 409]`）、`::test_cancel_and_summary_no_deadlock`（Barrier 取消與摘要 8 輪，取消恆 200、摘要恆 200、保留已釋放）、`::test_cancel_overdue_turns_expired`（會員、後台各一，DB 為 4 即已 COMMIT）、`::test_cancel_in_progress_is_409`、`::test_cancel_non_pending_is_409`、`::test_cancel_releases_reserved_points`、`::test_cancel_releases_reserved_coupon`。突變證據 `docs/reports/evidence/phase-6a/task-12-mutation.txt`。

### 15. `tour` 與子表：`PATCH /admin/product/status`、`PATCH /admin/product/:tour_id`、`DELETE /admin/product`、結帳預鎖

P6a Task 14（fix round 3 改回 `FOR UPDATE`、fix round 4 加結帳預鎖、fix round 5 把預鎖移到取消舊單之後）、Task 15（編輯）、Task 16（刪除）。本節與清單的行號以 backend `1dfe631` 為準。本節寫上下架、編輯與刪除。

上下架（`controllers/product.js:1404-1444`，`patch_tourStatus`）：

1. `BEGIN`（`:1411`）。
2. `tour` `FOR UPDATE`，`ORDER BY tour_id`（`:1415`）：對去重後的 id 一趟鎖住。鎖到的列數少於 id 數（middleware 檢查之後、鎖之前有行程被刪）→ `ROLLBACK`、404 `查無此項目`（`:1418-1422`）。
3. `UPDATE tour SET status, updated_at`（`:1424`），`COMMIT`（`:1427`）。
4. 取得 `tour` 之後還可能等什麼：見下方「`tour` 取鎖路徑清單」第 1 列。

編輯（`controllers/product.js:1239-1401`，`patch_tourInfo`，Task 15；單一交易；`pool.connect()` 在 `try` 內（`:1250`），`finally` 以 `client?.release()` 釋放（`:1399`），連線取得失敗時不會對 `undefined` 呼叫 `release`）：

1. `BEGIN`（`:1251`）。
2. `SELECT type, item FROM public."tour" WHERE tour_id = $1 FOR UPDATE`（`:1255`）：只鎖單一 `tour`，這是交易的第一個鎖，取得它之前本交易沒有持有任何鎖。查無 → `ROLLBACK`、404；`product_type`／`product_item` 與現值不同、或子資料與 `item` 不符 → `ROLLBACK`、400（`:1256-1266`）。
3. `UPDATE tour`（`:1270`，不含 `status`，同一列已被本交易鎖住）。
4. 依 `item` 只碰一組子表：`tour_detail` UPDATE（`:1291`）；或 `restaurant` UPDATE（`:1303`）→ `restaurant_business` DELETE（`:1313`）與逐筆 INSERT（`:1316`）→ `restaurant_menu` DELETE（`:1321`）與逐筆 INSERT（`:1324`）；或 `hotel` UPDATE（`:1333`）→ 房型：先（只有請求裡有不帶 `hotel_room_id` 的新房型時）`SELECT title FROM public."hotel_room" WHERE hotel_id = $1`（`:1350`，不加鎖，讀出本飯店既有房型名稱），再逐個房型：帶 `hotel_room_id` 者 `SELECT title FROM public."hotel_room" WHERE hotel_room_id = $1 AND hotel_id = $2 FOR UPDATE`（`:1356`）、`UPDATE hotel_room`（`:1366`），不帶者先比對名稱（`:1371`，與既有房型或同一次請求內先前的新房型同名 → `ROLLBACK`、400 `房型名稱不可重複`）再 INSERT（`:1376`）。
5. `COMMIT`（`:1384`）。任何一步失敗都 `ROLLBACK`。
6. 取得 `tour` 之後還可能等什麼：見下方「`tour` 取鎖路徑清單」第 8 列與例外 3。

刪除（`controllers/product.js:1446-1524`，`delete_tourProduct`，Task 16；單一交易；`pool.connect()` 在 `try` 內（`:1458`），`finally` 以 `if (client) client.release()` 釋放（`:1521-1523`）；middleware 的存在檢查是不加鎖的 `SELECT`，回 404 `查無此項目`，鎖內另有筆數檢查）：

1. `BEGIN`（`:1459`）；`tour_ids` 先去重（`:1456`）。
2. `SELECT tour_id FROM public."tour" WHERE tour_id = ANY($1) ORDER BY tour_id FOR UPDATE`（`:1460-1463`）：這是連線上的第一個鎖，取得它之前本交易沒有持有任何鎖。鎖到的列數少於去重後的 id 數（middleware 檢查之後、鎖之前有行程被刪）→ `ROLLBACK`（`:1466`）、404 `查無此項目`（`:1467`）。
3. 引用檢查：對 `order_item`、`cart_item`、`review`、`hidden_play`（`DELETE_BLOCKING_TABLES`，`:1447`）各一句不加鎖的 `SELECT DISTINCT tour_id … WHERE tour_id = ANY($1)`（`:1473-1476`）；任一命中 → `ROLLBACK`（`:1481`）、409 `行程已被訂單、購物車、評論或秘境分享引用，請改用下架`，`data.blocked = [{ tour_id, reasons }]`，依 `tour_id` 遞增、`reasons` 依上列表名順序（`:1479-1482`）。
4. 九句 DELETE（`:1488-1498` 的陣列，`:1499-1501` 逐句執行）：`favorite`（`:1489`）、`notification`（`:1490`）、`tour_detail`（`:1491`）、`restaurant_business`（`:1492`）、`restaurant_menu`（`:1493`）、`restaurant`（`:1494`）、`hotel_room`（`:1495`）、`hotel`（`:1496`）、`tour`（`:1497`），全部 `WHERE … tour_id = ANY($1)`（或以 `restaurant_id`／`hotel_id` 子查詢）。
5. `COMMIT`（`:1502`）。`catch`：`ROLLBACK`（`:1511`）；`error.code === '23503'`（防禦；鎖住 `tour` 之後不該撞外鍵）→ 409 同一句訊息，沒有 `data`，並以 `console.error` 記錄 `error.constraint`（`:1514-1517`）。
6. 取得 `tour` 之後還可能等什麼：見下方「`tour` 取鎖路徑清單」第 9 列與例外 2。

鎖模式：照原計畫用 `FOR UPDATE`（使用者 2026-12-02 裁決；Task 14 曾改為 `FOR NO KEY UPDATE`，fix round 3 改回，Task 15 的編輯也照原計畫用 `FOR UPDATE`，只鎖單一 `tour`；Task 16 的刪除同樣用 `FOR UPDATE`，依 `tour_id` 一趟鎖多列）。子表 INSERT 的 FK 檢查會對被引用的 `tour` 列取 `FOR KEY SHARE`，與 `FOR UPDATE` 互斥（各路徑見下方清單）。

結帳預鎖（fix round 4 加入、fix round 5 移位）：結帳 `controllers/checkout.js:50-53` 在 `cancelPendingOrders`（`:43`）之後、讀行程狀態（`:55`）與逐筆 INSERT `order_item`（`:83`）之前，先對購物車內所有不重複的 `tour_id` 一趟 `SELECT tour_id FROM tour WHERE tour_id = ANY($1) ORDER BY tour_id FOR KEY SHARE`，持有到 COMMIT（`:99`）。沒有這一步時，`order_item` 逐筆 INSERT 的 FK 檢查依 `cart_item_id` 順序（隨機 uuid，不是 `tour_id` 順序）各取一個 `tour` 的 KEY SHARE，與依 `tour_id` 取 `FOR UPDATE` 的多筆上下架順序相反，會成環（40P01，已重現）。現在兩邊都依 `tour_id` 遞增取 `tour` 鎖，`tour` 與 `tour` 之間不會反向；逐筆 INSERT 時 KEY SHARE 已持有（清單第 4 列）。Task 16 的多筆刪除（`ORDER BY tour_id FOR UPDATE`，`:1461`）也依 `tour_id` 遞增取 `tour` 鎖。

**fix round 4 的放置曾引入四方環（fix round 5 已消除）**：預鎖放在 `cancelPendingOrders` 之前時，結帳變成「持有 `tour` 的 KEY SHARE，再在 `cancelPendingOrders`（`utils/trade.js:229`）等 `orders`」，多了 `tour → orders` 這條等待邊。它可以與下面三條路徑組成四方環（由讀碼推論，未重現；整個四方環沒有決定性測試，牽涉四方，但環上第 1 條邊「持有 `tour` 等 `orders`」已由 `tests/test_checkout_tour_lock.py::test_checkout_holds_no_tour_lock_while_waiting_for_orders` 守住）：

1. 結帳 C：持有 `tour` 的 KEY SHARE，等 `orders`（`utils/trade.js:229`，被 notify 持有）。
2. notify 結算 N：持有 `orders`（`lockOrder`，`utils/trade.js:24`／`:26`），等 `cart`（`utils/trade.js:384`，被加入購物車持有）。
3. 加入購物車 A：持有 `cart`（`controllers/cart.js:31`），等 `tour`（`cart_item` INSERT，`controllers/cart.js:53`，FK 檢查隱含 KEY SHARE，被多筆上下架持有）。
4. 多筆上下架 T：持有 `tour` X 的 `FOR UPDATE`（`controllers/product.js:1415`），等 `tour` Y（被 C 持有 KEY SHARE）。

C → N → A → T → C。fix round 5 的消除方式：把預鎖移到 `cancelPendingOrders` 之後（`controllers/checkout.js:43` → `:50-53`），結帳的取鎖順序變成 `user → orders → tour`，取得 `tour` 之後的等待見下方「`tour` 取鎖路徑清單」第 2 列。預鎖移位後，上面的環在第 1 條邊斷開；該邊的測試見清單第 2 列。

無環的論證（針對 `tour`，建立在 grep 結果上）：`git -C backend grep -nE "FOR UPDATE|FOR NO KEY UPDATE|FOR SHARE|FOR KEY SHARE" HEAD -- src`（HEAD `1dfe631`）共 28 個命中，其中 7 個是 `//` 行註解（`controllers/admin.js:293`、`controllers/checkout.js:40`、`controllers/product.js:1345`、`:1412`、`middlewares/product/index.js:355`、`utils/roles.js:4`、`utils/trade.js:20`），排除後是 21 處明確上鎖語句；`controllers/product.js:821-1047` 的區塊註解內沒有命中。鎖 `tour` 的有四處：`controllers/product.js:1255`（編輯，`FOR UPDATE`，單一列）、`:1415`（上下架，`FOR UPDATE`，依 `tour_id`）、`:1461`（刪除，`FOR UPDATE`，依 `tour_id`）與 `controllers/checkout.js:51`（`FOR KEY SHARE`，依 `tour_id`）；其中編輯的 `:1255` 只鎖一列，編輯、上下架與刪除的 `tour` 鎖都是那條連線取得的第一個鎖。鎖 `hotel_room` 的只有 `controllers/product.js:1356`（編輯）。其餘 16 處鎖的是 `user_coupon`（`controllers/admin.js:304`）、`cart`／`cart_item`（`controllers/cart.js:31`、`:41`、`:101`、`:152`、`:157`；`utils/trade.js:384`）、`user`（`controllers/checkout.js:29`、`controllers/userinfo.js:159`、`utils/roles.js:16`）、`payment`（`controllers/newebpay.js:150`）、`orders`（`utils/trade.js:24`、`:26`、`:229`）、`user_coupon`（`utils/trade.js:303`）、`user_level`（`utils/trade.js:314`）。Task 16 重核：刪除路徑新增的明確鎖只有 `:1461` 一處；`cart.js` 與 `collection.js` 只多了 `catch` 內的 404 分支，沒有新增鎖語句（`controllers/cart.js` 的鎖行號是 `:31`、`:41`、`:101`、`:152`、`:157`）。

**`tour` 取鎖路徑清單**

每一列是一條會對 `tour` 取鎖的路徑，明確上鎖與隱含 FK KEY SHARE 都算；行號為 `1dfe631`。**取得 `tour` 之後還可能等什麼，只以本表最後一欄為準，全檔其他位置一律指向本表。** 最後一欄只能填「無」、「見例外 1」、「見例外 2」、「見例外 3」，後接理由。

範圍：`git -C backend grep` 對 `tour` 本表的 INSERT／UPDATE／DELETE（`product.js:641`、`:1270`、`:1424`、`:1497`），加上上列四處明確鎖，以及 9 張子表的 INSERT。`controllers/product.js:821-1047` 是區塊註解（`post_Touradd` 未匯出，`:1681` 是 `// post_Touradd,`），其中的 `INSERT tour`（`:952`）與子表 INSERT（`:962`、`:978`、`:1011`）不是執行路徑，不列入。`:1424` 的 UPDATE 在第 1 列的同一交易內，`:1270` 的 UPDATE 在第 8 列的同一交易內，`:1497` 的 DELETE 在第 9 列的同一交易內。

| # | 路徑 | 語句（`file:line`） | 鎖模式 | 在交易內？ | 取得 `tour` 之後還可能等什麼 |
|---|---|---|---|---|---|
| 1 | 上下架 PATCH（`patch_tourStatus`） | `controllers/product.js:1415` | 明確 `FOR UPDATE`，`ORDER BY tour_id`，一句鎖多列 | 是（`BEGIN` `:1411`、`COMMIT` `:1427`） | 無。同一語句內只為其餘 `tour` 列排隊（依 `tour_id` 遞增）；其後只有 `UPDATE tour`（`:1424`，同批已鎖的列）與 `COMMIT`，不取其他表的鎖。 |
| 2 | 結帳預鎖 | `controllers/checkout.js:51` | 明確 `FOR KEY SHARE`，`ORDER BY tour_id`，一句鎖多列 | 是（`BEGIN` `:26`、`COMMIT` `:99`） | 無。同一語句內只為其餘 `tour` 列排隊（依 `tour_id` 遞增）；其後 `:55-66` 只有不加鎖的讀取；`:75` INSERT `orders` 的 FK 檢查對 `user` 取 KEY SHARE，該列在 `:29` 已由本交易自己持有 `FOR NO KEY UPDATE`，`orders` 本身是剛建的新列；`:83` 見第 4 列。取消舊單（`:43`）在預鎖之前。「持有 `tour` 時不等 `orders`」由 `tests/test_checkout_tour_lock.py::test_checkout_holds_no_tour_lock_while_waiting_for_orders` 守住。 |
| 3 | 加入購物車的 `cart_item` INSERT | `controllers/cart.js:53` | 隱含 `FOR KEY SHARE`（FK 檢查） | 是（`BEGIN` `:23`、`COMMIT` `:60`） | 無。只有 `:41` 的 `FOR UPDATE` 鎖到零列才走 `:53`（有符合的既有列走 `:48` UPDATE，不取 `tour`），所以此時沒有持有任何 `cart_item` 列；INSERT 的另一個 FK（`cart`）指向 `:31` 本交易已 `FOR UPDATE` 的列；其後 `:58` `recalcCartTotal` 只 UPDATE 同一列 `cart`，接著 `COMMIT`。 |
| 4 | 結帳的 `order_item` INSERT | `controllers/checkout.js:83` | 隱含 `FOR KEY SHARE`（FK 檢查） | 是（同第 2 列） | 無。每筆 `row.tour_id` 都在預鎖集合內（`lines` 限制在 `ci.tour_id = ANY($3)`，與預鎖同一個陣列，`:63`、`:65`），KEY SHARE 已在第 2 列持有；另一個 FK（`orders`）指向 `:75` 本交易剛建的列。結帳是唯一在同一交易內對多個 `tour` 取 KEY SHARE 的路徑，其餘子表 INSERT 各只引用一個 `tour`。 |
| 5 | `notification` INSERT | `controllers/admin.js:140`、`controllers/promotion.js:107` | 隱含 `FOR KEY SHARE`（FK 檢查） | 否（`pool.query` 單句自動提交；`admin.js:139-144` 一次送出多句、各自獨立；`promotion.js:95-123` 迴圈逐句 `await`） | 無。單句，語句之外不持有任何鎖；`notification` 只有 `tour_id` 一個 FK（`migrations/V1__tripeasy_sql.sql:214`）。 |
| 6 | `favorite`／`review`／`hidden_play` INSERT | `controllers/collection.js:76`、`controllers/product.js:1550`、`:1582` | 隱含 `FOR KEY SHARE`（FK 檢查；同一句另對 `user` 取 KEY SHARE） | 否（`pool.query` 單句自動提交） | 見例外 1。雙 FK，可能持有 `tour` 的 KEY SHARE 再等 `user`。 |
| 7 | `post_admin_product` 的子表 INSERT（`tour_detail`、`restaurant`、`hotel`） | `controllers/product.js:674`、`:701`、`:748`（同一交易 `:641` INSERT 新 `tour`） | 隱含 `FOR KEY SHARE`，引用同一交易 `:641` 新建的 `tour` | 是（`BEGIN` `:632`、`COMMIT` `:781`） | 無。`:641` 到 `COMMIT` 之間只有 INSERT（含 `restaurant_business`、`restaurant_menu`、`hotel_room`），引用的都是本交易新建的列（`tour`、`restaurant`、`hotel`），別的交易看不到這些列、不可能持有它們的鎖；沒有 SELECT、UPDATE 或明確鎖。 |
| 8 | 編輯（`patch_tourInfo`） | `controllers/product.js:1255` | 明確 `FOR UPDATE`，單一 `tour` 列（`WHERE tour_id = $1`），交易的第一個鎖；其後 `UPDATE tour`（`:1270`）是同一列 | 是（`BEGIN` `:1251`、`COMMIT` `:1384`） | 見例外 3。取得 `tour` 之後只會為本 `tour` 自己的子表列（`tour_detail`；`restaurant` → `restaurant_business`、`restaurant_menu`；`hotel` → `hotel_room`）排隊，不取任何其他表的鎖，也不再請求任何 `tour`。 |
| 9 | 刪除（`delete_tourProduct`） | `controllers/product.js:1461` | 明確 `FOR UPDATE`，`ORDER BY tour_id`，一句鎖多列；其後 `DELETE FROM tour`（`:1497`）是同批已鎖的列 | 是（`BEGIN` `:1459`、`COMMIT` `:1502`） | 見例外 2。同一個交易內，取得 `tour` 之後依序：不加鎖地讀 `order_item`、`cart_item`、`review`、`hidden_play`（`:1473-1476`，不等鎖）；DELETE `favorite`（`:1489`）與 `notification`（`:1490`），可能等其他交易單句寫入的列鎖；DELETE 六張子表（`:1491-1496`），列鎖在 `tour` 之後才取、別的路徑被 `tour` 鎖擋在前面；最後 `DELETE FROM tour`（`:1497`）。 |

**清單第 6、9、8 列的三類例外**（編號沿用：例外 1 對第 6 列，例外 2 對第 9 列，例外 3 對第 8 列）

1. **雙 FK 的單句 INSERT**（清單第 6 列）。一個 INSERT 對 `user` 與 `tour` 各取 KEY SHARE，先後順序不論，都可能持有 `tour` 的 KEY SHARE 再等 `user`。為什麼不成環：
   - 前提：`user` 列的 KEY SHARE 除了與 `FOR UPDATE` 互斥，也與 DELETE、改 key 的 UPDATE 互斥。key 指任何非部分、非表達式唯一索引的欄位（含主鍵）；`user` 上就是 `user_id`。所以要確認這兩類語句不存在。以下以 `git -C backend grep`（HEAD `1dfe631`）核對：(a) 程式沒有任何 `DELETE FROM "user"`（`git -C backend grep -nE 'DELETE\s+FROM\s+(public\.)?"user"' -- src migrations` 無命中；刪 `user` 列只可能是手動 SQL，不在應用程式路徑內；`migrations` 沒有任何 `ON DELETE` 子句（無級聯刪除））；(b) 沒有改 `user_id` 的 UPDATE（對 `"user"` 的 UPDATE 只有 `controllers/userinfo.js:95`、`:176`、`:190`、`controllers/userProfile.js:55`、`middlewares/userinfo/index.js:122`、`:316`、`:394` 與 `utils/roles.js` 的改角色，SET 的欄位是 `login_attempts`、`locked_datetime`、`login_method`、`password`、`avatar_url`、`updated_at`、`name`、`preference1~3`、`role`，沒有 `user_id`）；(c) `user_email_lower_key` 是 `lower(email)` 的表達式唯一索引（`migrations/V3__p2_user_auth.sql:3`），不符合 key 的定義，UPDATE `email` 不算改 key。
   - 所以 `user` 列上會擋 KEY SHARE 的只剩明確的 `FOR UPDATE`：`user` 的明確鎖只有 `controllers/checkout.js:29`、`utils/roles.js:16`（都是 `FOR NO KEY UPDATE`，不與 KEY SHARE 互斥）與 `controllers/userinfo.js:159`（Google 登入，`FOR UPDATE`）。這些 INSERT 因此只可能等 Google 登入的交易。
   - 那條 Google 登入交易（`:155` BEGIN 到 `:227` COMMIT）對交易表只 INSERT 新列（含 `point_record`，`:217`；新使用者的 `user_level`，`:213`），不等交易表既有列的鎖；其餘是自己已鎖的 `user` 列（`:176`、`:190` UPDATE）與 `socialLogin`（`:183`、`:197`、`:221`）、新使用者的 INSERT `user`（`:206`）。它不取任何 `tour` 鎖，也不等持有 `tour` 的交易，等待鏈在它結束。
2. **刪除的子資料 DELETE**（清單第 9 列）。刪除持有該批 `tour` 的 `FOR UPDATE`（`controllers/product.js:1461`）之後，在同一個交易內執行四句不加鎖的引用查詢（`:1473-1476`）與九句 DELETE（`:1489-1497`）。核對結果（HEAD `1dfe631`）：
   - 前提 a（別的交易在本交易持有 `tour` 鎖時，不能對這批 `tour` 新增子列）：對 `tour` 取 KEY SHARE 的子表 INSERT（清單第 3、4、5、6 列；第 7 列只引用自己新建的 `tour`）在 `tour` 被 `FOR UPDATE` 期間只能排隊。它們若在本交易取得 `tour` 之前就已取得 KEY SHARE，則由 `:1461` 這一句等它們提交，之後的引用查詢以新的語句快照看得到它們的列（READ COMMITTED）；若在之後，則等到本交易提交，`tour` 已被刪除，FK 檢查丟 23503（加入購物車與收藏轉 404，見 §9、§11；`notification` INSERT 沒有轉換，回 500，見 Task 16 報告觀察項；`review`、`hidden_play` 要先買過才能寫，有 `order_item` 時刪除一定回 409，不會競爭，spec §13 第 5 點）。所以本交易看到的引用就是最終結果，檢查到刪除之間不會多出引用。
   - 前提 b：引用查詢（`:1473-1476`）是不加鎖的 `SELECT`，不等列鎖。`cart_item`、`order_item` 只讀不鎖，所以刪除沒有「持有 `tour` 再等 `cart`／`cart_item`／`orders`」這種邊。
   - 前提 c（`favorite`）：寫入語句只有 `controllers/collection.js:76`（INSERT，新列；`ON CONFLICT DO NOTHING`）與 `:120`（DELETE `WHERE favorite_id = $1 AND user_id = $2`），皆 `pool.query` 單句自動提交，沒有 UPDATE（`git -C backend grep -nEi '(INSERT INTO|UPDATE|DELETE FROM)\s+(public\.)?"?(favorite|notification)"?\b' HEAD -- src`）。本交易的 `DELETE FROM favorite`（`:1489`）只可能等 `:120` 那一句的列鎖，該句不再請求任何其他鎖；INSERT 的新列對本交易的快照不可見，不等。
   - 前提 d（`notification`）：寫入語句只有 `controllers/admin.js:140`（INSERT）、`:223`（UPDATE `SET change_desc … WHERE tour_id = $2`）、`:247`（DELETE `WHERE tour_id = $1`）與 `controllers/promotion.js:107`（INSERT）、`:113`（UPDATE，不改 `tour_id`）、`:145`（DELETE `WHERE tour_id = ANY($1::uuid[])`），皆 `pool.query` 單句自動提交（`admin.js:139-144`、`:222-226`、`:246-249` 以 `Promise.all` 各自取得連線；`promotion.js:95-123` 迴圈逐句 `await`）。UPDATE 與 DELETE 只持有 `notification` 列鎖到語句結束，不請求 `tour` 或其他表的鎖（UPDATE 不改 `tour_id`，不做 FK 檢查）；INSERT 見前提 a。所以本交易的 `DELETE FROM notification`（`:1490`）只可能等這幾句的列鎖。
   - 前提 e（`tour_detail`、`restaurant`、`restaurant_business`、`restaurant_menu`、`hotel`、`hotel_room`）：寫入者只有新增商品（INSERT 新列，清單第 7 列）、編輯（清單第 8 列，列鎖在 `:1255` 取得 `tour` 之後才取）與本刪除（本節「例外 3」的 grep，HEAD `1dfe631`）。編輯與刪除對同一個 `tour` 都先取 `FOR UPDATE`（`:1255`、`:1461`），互斥，所以本交易 DELETE 這六張表（`:1491-1496`）時，不會有編輯持有它們的列鎖；這六張表被 FK 引用的只有三條（`restaurant_business`、`restaurant_menu` → `restaurant`，`hotel_room` → `hotel`，查 `pg_constraint` 的 `confrelid`；`tour_detail`、`restaurant_menu`、`restaurant_business`、`hotel_room` 不被任何 FK 引用，`favorite`、`notification` 也不被引用），沒有別的表的 FK 檢查會對它們取鎖。原「檢查結果」第 8 點的 `hotel_room` 已知缺口因此消除。
   - 前提 f（`DELETE FROM tour` 的 RI 檢查，`:1497`）：9 條 FK（`tour_detail`、`restaurant`、`hotel`、`notification`、`cart_item`、`order_item`、`review`、`hidden_play`、`favorite` 的 `*_tour_id_fkey`，查 `pg_constraint` 的 `confrelid`，皆無 `ON DELETE`）的檢查對仍存在的子列取 `FOR KEY SHARE`。`tour_detail`、`restaurant`、`hotel`、`notification`、`favorite` 的列在本交易內已先刪（`:1489-1496`），查不到；`order_item`、`cart_item`、`review`、`hidden_play` 在 `:1473-1476` 已確認沒有列，且前提 a 保證之後不會出現。所以這一步沒有列可鎖，不等。
   - 不成環：刪除取得 `tour` 之前，連線上沒有持有任何鎖（`:1459` `BEGIN` 之後第一句就是 `:1461`）；`tour` 與 `tour` 之間依 `tour_id` 遞增（與上下架 `:1415`、結帳預鎖 `controllers/checkout.js:51` 同序），等待 `tour` 的對象與其後的等待見清單第 1、2、3、5、6、8 列：第 5、6 列的單句 INSERT 也會持有 KEY SHARE，其中第 6 列另可能再等 `user`（例外 1，等待鏈在 Google 登入交易結束）；這些單句在 `tour` 上排隊時，不持有本交易會請求的任何列鎖（它們的新列對本交易不可見）。取得之後，唯一可能等的是前提 c、d 的單句語句（`favorite`、`notification` 的列鎖），那些語句在 `tour`、`cart`、`orders`、`user` 上不持有也不請求鎖，所以沒有從它們回到刪除或 `tour` 的邊。與加入購物車：購物車持有 `cart` 再請求 `tour`（清單第 3 列），刪除持有 `tour` 之後不請求 `cart`，所以兩者只會是「購物車等刪除」（購物車回 404）或「刪除等購物車」（刪除回 409），不會互等。測試：`tests/test_product_delete.py::test_cart_first_then_delete_is_409`、`::test_delete_first_then_cart_is_404`、`::test_delete_first_then_favorite_is_404`（決定性）。
   - **已知缺口（推定，尚未重現，不寫測試，本 Task 不修）：`notification` 的多列單句互等。** 本交易的 `DELETE FROM notification WHERE tour_id = ANY($1)`（`:1490`）與前提 d 列出的四句寫入：`admin.js:223`（UPDATE）、`:247`（DELETE）、`promotion.js:113`（UPDATE）、`:145`（多 tour 的 DELETE），共五句，都是以 `tour_id` 過濾 `notification` 的單句，同一行程可能有多列 `notification`，所以一句可能鎖多列，各自依掃描順序逐列取列鎖；除刪除之外的四句不持有 `tour`，所以 `tour` 鎖擋不住它們。任兩句若以相反順序鎖同一批 `notification` 列才會互等。五句都是以 `tour_id` 過濾同一張表，計畫通常相同，但沒有證明。除刪除之外的四句彼此原本就有同樣的可能，不是本 Task 新增的。
   - 子列鎖持有者取得鎖之後的等待（`cart_item` 的 `controllers/cart.js:41`、`:157`、`:106`，`utils/trade.js:386`）由規範順序與 §6（步驟 5 至 7）、§9 涵蓋，本段不重述。

3. **編輯的子表列鎖**（清單第 8 列）。編輯持有 `tour` 的 `FOR UPDATE`（`controllers/product.js:1255`）之後，會為本 `tour` 自己的子表列排隊：`tour_detail`、`restaurant`、`hotel` 的 UPDATE（`:1291`、`:1303`、`:1333`，`FOR NO KEY UPDATE` 等級），`restaurant_business`／`restaurant_menu` 的 DELETE 與 INSERT（`:1313`、`:1316`、`:1321`、`:1324`），`hotel_room` 的 `FOR UPDATE`、UPDATE、INSERT（`:1356`、`:1366`、`:1376`）。規範順序把這些子表排在 `tour` 之後；為什麼不成環，要確認「持有這些表列鎖的每一個路徑，事後都不會回頭等 `tour`」。**這個論證只就「回到 `tour` 的等待邊」而言**；`hotel_room` 多列之間的取鎖順序：編輯（`:1255`）與刪除（`:1461`）對同一個 `tour` 都先取 `FOR UPDATE`，所以不會同時進入同一間飯店的 `hotel_room`（原「檢查結果」第 8 點的缺口，Task 16 已解決，見該點與例外 2 前提 e）。核對方式與結果（HEAD `1dfe631`）：
   - 引用這六張表的 FK 只有三條，都是子表指向 `restaurant` 或 `hotel`（`restaurant_business_restaurant_id_fkey`、`restaurant_menu_restaurant_id_fkey`、`hotel_room_hotel_id_fkey`；查 `pg_constraint` 的 `confrelid`）：`hotel_room`、`restaurant_menu`、`restaurant_business`、`tour_detail` 沒有被任何 FK 引用，`restaurant`、`hotel` 只被上述子表引用。`cart_item`／`order_item` 以文字 `room_type` 對應 `hotel_room.title`，沒有 FK，不會因 FK 取得 `hotel_room` 的鎖。這六張表上的 trigger 都是 `set_updated_at`，只改本列。
   - 對這六張表寫入或上鎖的語句，用兩個 grep 核對（HEAD `1dfe631`，排除 `controllers/product.js:821-1047` 的區塊註解，那裡的 `INSERT`（`:962`、`:978`、`:997`、`:1011`、`:1027`）不是執行路徑）：
     - 寫入語句：`git -C backend grep -nEi '(INSERT INTO|UPDATE|DELETE FROM)\s+(public\.)?"?(tour_detail|restaurant|restaurant_business|restaurant_menu|hotel|hotel_room)"?\b' -- src`，區塊註解外的命中全部在 `controllers/product.js`，只有三類：（a）新增商品 `post_admin_product` 的 INSERT（`:674`、`:701`、`:716`、`:731`、`:748`、`:766`），列是同交易新建的，別的交易看不到，見清單第 7 列；（b）編輯（`:1291`、`:1303`、`:1313`、`:1316`、`:1321`、`:1324`、`:1333`、`:1366`、`:1376`，加上上鎖的 `:1356` 與不加鎖的同名檢查 `SELECT`（`:1350`）），本例外；（c）刪除 `delete_tourProduct` 的 DELETE（`:1491`、`:1492`、`:1493`、`:1494`、`:1495`、`:1496`，以字串陣列 `:1488-1498` 逐句執行），在 `BEGIN`（`:1459`）之後、`tour` 的 `FOR UPDATE`（`:1461`）之後才執行，最後 `DELETE tour`（`:1497`），所以它在請求 `tour` 時不持有任何子表列鎖，取得 `tour` 之後等這六張表也被編輯擋在 `tour` 前面（例外 2 前提 e）。
     - 表名出現處：`git -C backend grep -nE 'tour_detail|hotel_room|hotel_booking|restaurant_|"hotel"|"restaurant"' -- src ':!src/controllers/product.js'` 的命中只有 `middlewares/cart/index.js:50`、`:70`、`:89`、`:103`、`:191`、`:211`、`:230`、`:244`（呼叫 `hotel_booking`、`restaurant_booking`、view `restaurant_business_parsed`、`restaurant_isClosed`，都是函式或 view 的讀取）與 `utils/Validator/product_Validator.js:181`、`:182`、`:183`、`:187`（皆為註解，說明欄位長度與上限對應的資料表）、`:641`（欄位名 `hotel_room_id`）；`controllers/checkout.js`、`controllers/cart.js`、`utils/trade.js`、`controllers/newebpay.js` 沒有任何命中。`controllers/product.js` 內其餘命中：`:202`、`:204`（函式名 `public.tour_tour_detail`，不是這張表）、`:1129`、`:1154`、`:1168`、`:1183`、`:1193`、`:1212`（`get_tourDetail` 的 SELECT，不加鎖）、`:1486`、`:1487`（`delete_tourProduct` 內嵌在 DELETE 裡取 `restaurant_id`、`hotel_id` 的子查詢，不加鎖）。`migrations` 沒有任何 `FOR UPDATE`／`FOR SHARE`／`LOCK TABLE`，函式與 view 的讀取是 MVCC 快照讀，不取列鎖。
   - 編輯本身：`tour` 是交易的第一個鎖，取得它時本交易沒有持有任何其他鎖，之後只取本 `tour` 的子表列鎖，不再請求 `tour`。兩個編輯同一個 `tour` 會在 `:1255` 排隊；編輯不同 `tour` 時，子表列屬於各自的 `tour`；`hotel_room` 的 `WHERE hotel_room_id = $1 AND hotel_id = $2` 讓別家飯店的房型不符條件，不會被鎖，也就不會等別的編輯。
   - 房型同名檢查（fix round 1，`:1348-1374`）：在已持有該 `tour` 的 `FOR UPDATE`（`:1255`）的交易內，用不加鎖的 `SELECT title`（`:1350`）讀本飯店既有房型名稱，與同一次請求內先前的新房型一起比對，同名就 `ROLLBACK` 回 400；通過才 INSERT（`:1376`）。為什麼不會與其他寫入競爭（檢查到 INSERT 之間不會有別人插入同名房型）：對**既有**飯店的 `hotel_room` 做 INSERT 的只有編輯這一條路徑（上面（a）新增商品建立的是新的 `hotel_id`，提交前別的交易看不到；（c）刪除只會減少房型），而編輯都先取同一個 `tour` 的 `FOR UPDATE`，所以同一間飯店的兩個編輯是串行的；READ COMMITTED 下，每一句查詢都看得到先前已提交的列，前一個編輯提交後，後一個編輯在取得鎖之後讀到的就是含它新增房型的結果。這個 `SELECT` 不加 `FOR UPDATE`，因為 `tour` 鎖已經提供互斥，再加鎖只會增加 `hotel_room` 的鎖範圍（`hotel_room` 的取鎖順序見「檢查結果」第 8 點（Task 16 已解決））。
   - 所以沒有從子表列鎖持有者回到 `tour` 的等待邊，不成環。Task 16 重核：刪除在 `:1461` 先取得 `tour` 才碰這六張表（例外 2），持有這六張表列鎖的路徑仍只有新增商品（新列）、編輯與刪除本身，結論不變。

整個四方環本身沒有決定性測試；環上第 1 條邊的測試見清單第 2 列。

與其他路徑的關係：

- **刪除商品（`delete_tourProduct`，`controllers/product.js:1446-1524` 起）**：取鎖與之後的等待見本節「刪除」與清單第 9 列、例外 2。`FOR UPDATE`（`:1461`）與上下架、編輯的 `FOR UPDATE` 互斥，與結帳預鎖的 KEY SHARE 也互斥；三條路徑取 `tour` 鎖的順序都是 `tour_id` 遞增，`tour` 與 `tour` 之間不會反向。刪除提交之後，才醒來的子表 INSERT 會丟 23503：加入購物車與收藏轉 404（§9、§11）；`notification` INSERT（`controllers/admin.js:140`、`controllers/promotion.js:107`）的 `catch` 沒有處理 23503，回 500（Task 16 報告觀察項，留給 Task 20）；`review`、`hidden_play` 不會競爭，見例外 2 前提 a。
- **子表 FK 對 `tour` 隱含的 `FOR KEY SHARE`**：INSERT 下列 9 張子表時，FK 檢查會對被引用的 `tour` 列取 `FOR KEY SHARE`；各路徑的行號與取得之後的等待見清單第 3 至 7 列：`cart_item`、`order_item`、`favorite`、`review`、`hidden_play`、`notification`、`tour_detail`、`restaurant`、`hotel`。子表的 UPDATE 不改 `tour_id`，不會做 FK 檢查，也就不取 `FOR KEY SHARE`（以 `git -C backend grep -nE 'UPDATE\s+(public\.)?"?(order_item|notification|cart_item|favorite|review|hidden_play|tour_detail|restaurant|hotel|hotel_room)"?\b' -- src` 在 `1dfe631` 逐句核對，命中如下；`favorite`、`review`、`hidden_play` 沒有 UPDATE 語句）：`controllers/product.js:1291`、`:1303`、`:1333`（`tour_detail`、`restaurant`、`hotel`，`WHERE tour_id = $1` 只在條件中）、`:1366`（`hotel_room`，只改 `capacity`、`room_count`、`image`、`image_desc`）、`controllers/admin.js:223` 與 `controllers/promotion.js:113`（`notification`，只改 `change_desc` 或 `type`、`discount`、日期、`promo_price`）、`controllers/cart.js:48`（`cart_item` 的 `quantity`）、`utils/trade.js:132`（`order_item` 的 `payment_status`）。migrations 的 trigger（`set_updated_at`，`migrations/V2__tripeasy_trigger.sql:3`）只改 `updated_at`，不改 key。`FOR KEY SHARE` 與 `FOR UPDATE` 互斥，見 spec §6.3。
- **KEY SHARE 持有者取得之後的等待**：逐列見清單第 3、4、5、6、7 列的最後一欄，本節不重述。
- **編輯商品（`patch_tourInfo`，`controllers/product.js:1239` 起）**：見本節「編輯」與清單第 8 列、例外 3。與上下架、結帳預鎖、刪除的 `tour` 鎖都互斥（編輯是 `FOR UPDATE`），只鎖單一 `tour`，沒有多個 `tour` 之間的順序問題。

編輯的測試（`tests/test_admin_products.py`）：`::test_patch_waits_on_tour_lock_then_succeeds`（決定性：holder 持有該 tour 的 `FOR UPDATE` 不提交，請求以 `pg_stat_activity.query` 斷言卡在 `FROM public."tour"` 以 `FOR UPDATE` 結尾的語句，卡住時 `title` 還沒變，提交後 200）、`::test_patch_waits_on_hotel_room_lock_then_succeeds`（決定性：holder 持有某房型列的 `FOR UPDATE`，請求卡在 `FROM public."hotel_room"` 以 `FOR UPDATE` 結尾的語句，提交後 200 且 `room_count` 已更新）。fix round 1 另有錯誤路徑的連線處理測試：`tests/test_admin_products.py::_assert_no_open_tx` 在每個錯誤回應（查無行程、改大小分類、子物件不符、子列不存在、房型屬於別家、房型改名、房型同名）之後立刻用新連線對該 `tour`（有房型時連 `hotel_room`）做 `FOR UPDATE NOWAIT`，必須成功，並確認沒有 `idle in transaction` 的連線；`finish` 少了 `ROLLBACK` 時連線帶著未結束的交易回到 pool，鎖還在，這些測試會轉紅（`task-15-mutation.txt` 的 Fix round 1 F1）。突變：拿掉 `:1255` 的 `FOR UPDATE` 與拿掉 `:1356` 的 `FOR UPDATE` 各被上面對應的測試殺掉（`docs/reports/evidence/phase-6a/task-15-mutation.txt` M7、M8）。

上下架的測試：`tests/test_admin_products.py::test_status_waits_on_tour_lock_then_succeeds`（決定性：holder 持有該 tour 的 `FOR NO KEY UPDATE` 或 `FOR UPDATE`（模擬 Task 16 之後的刪除）不提交，請求以 `pg_stat_activity.query` 斷言卡在 `FROM public."tour"` 以 `FOR UPDATE` 結尾的語句，提交後 200）、`::test_status_waits_for_key_share_holder`（holder 持有 `FOR KEY SHARE` 模擬子表 FK 檢查不提交，請求卡在同一條 `FOR UPDATE` 語句，holder 提交後 200）、`::test_status_row_deleted_while_waiting_is_404_and_nothing_changes`（holder 未提交地刪掉其中一個 tour，提交後 404，另一個 tour 不變）、`::test_status_locks_tours_in_id_order`（請求卡在較大 id 的 tour 時，較小 id 的已被鎖住）。
結帳預鎖的測試（`tests/test_checkout_tour_lock.py`，共 6 支；`_setup` 先確認 ctid 前提：X（id 較大）的實體位置排在 Y 前面，建不到整批重建、10 批仍建不到就失敗，helper 為 `tests/conftest.py::reversed_physical_order`）：
- `::test_checkout_prelocks_tours_in_id_order_before_inserting_items`：決定性。holder 持有 Y 的 `FOR UPDATE`（Y 的 id 較小）；結帳卡在 `FOR KEY SHARE` 預鎖語句，此時 X 的 `FOR UPDATE NOWAIT` 探針仍能成功（證明結帳還沒拿到 X），holder 提交後結帳 200。
- `::test_checkout_returns_409_when_toggle_off_wins_the_prelock`：決定性。holder 對 Y 先 `FOR UPDATE` 再 `UPDATE tour SET status = 2` 不提交；結帳卡在預鎖語句，提交後回 409，該會員沒有新的 `orders`／`order_item`。
- `::test_checkout_only_orders_prelocked_tours_when_cart_gains_item_meanwhile`：決定性。holder 鎖 Y，結帳卡在預鎖；期間把 id 比 X、Y 都小的 Z 加入購物車（201，不被擋）；提交後結帳 200，回應的 `total_price` 等於 X 加 Y 的價格（不含 Z），`order_item` 只有 X、Y，Z 仍在 `cart_item`。
- `::test_checkout_holds_no_tour_lock_while_waiting_for_orders`（fix round 6，M25）：決定性。先結帳一次留下未付款舊單 O1（行程仍在購物車），holder 對 O1 `SELECT … FOR UPDATE` 不提交；第二次結帳卡在 `FROM public."orders"` 以 `FOR UPDATE` 結尾的語句（`utils/trade.js:229`），此時對購物車內每個 `tour` 的 `FOR UPDATE NOWAIT` 探針都要成功（結帳還沒拿 `tour` 鎖）；holder 提交後結帳 200、O1 變成已取消（2）。預鎖若移回 `cancelPendingOrders` 之前會紅。
- `::test_checkout_empty_cart_400_rolls_back_cancelled_pending_order`（fix round 6，回歸測試）：先結帳留下未付款單，清空購物車再結帳，回 400，舊單仍是 -1（取消舊單在 400 之前，ROLLBACK 一併回滾）。
- `::test_checkout_and_multi_tour_status_toggle_concurrently_no_500`：Barrier 8 輪，結帳與 `[X, Y]` 下架同時送出，不得 500；結帳只能是 200 或 409，`order_item` 筆數與結果一致。回歸測試，紅燈階段未觀察到 40P01。

刪除的測試（`tests/test_product_delete.py`，共 20 支）：
- 引用與 409：`::test_delete_blocked_by`（`order_item`／`cart_item`／`review`／`hidden_play` 各一，`reasons` 只有該表，行程與 `tour_detail` 還在，錯誤路徑之後 `_assert_no_open_tx`：新連線對該 `tour` `FOR UPDATE NOWAIT` 成功且沒有 `idle in transaction`）、`::test_delete_blocked_reports_every_reason_in_fixed_order_and_sorted_by_tour`。
- 可刪：`::test_delete_removes_all_children`（travel、food、hotel 各帶 `favorite`、`notification`，九張相關表全部 0 列，另一個未列入的行程完全不動）、`::test_delete_tour_without_children_really_deletes`、`::test_delete_duplicate_ids_is_200`、`::test_delete_batch_all_or_nothing`（一個被購物車引用則兩個都在、可刪那個的子資料沒動）、`::test_delete_unknown_id_is_404_and_nothing_deleted`、`::test_delete_validation_messages`。
- 鎖（決定性，holder 扮演競爭的一方、`wait_until_blocked_by`、以 `pg_stat_activity.query` 斷言卡在預期的語句）：`::test_delete_locks_tours_in_id_order`（較小 id 的 `tour` 已被鎖住；ctid 前提同 `test_status_locks_tours_in_id_order`）、`::test_delete_row_gone_while_waiting_is_404_and_nothing_changes`（卡在 `tour` 的 `FOR UPDATE`，holder 提交刪除後 404，另一行程不變，錯誤路徑已 ROLLBACK）、`::test_delete_holds_tour_lock_while_deleting_children`（holder 鎖住 `favorite` 列，刪除卡在 `DELETE FROM public."favorite"`，此時對 `tour` 的 `FOR KEY SHARE NOWAIT` 必須失敗，即引用檢查到刪除之間 `tour` 鎖還在；拿掉 `BEGIN`／`COMMIT` 必紅）。
- 與購物車、收藏的兩種先後（決定性）：`::test_cart_first_then_delete_is_409`、`::test_delete_first_then_cart_is_404`、`::test_delete_first_then_favorite_is_404`。
- 突變（`docs/reports/evidence/phase-6a/task-16-mutation.txt`）：四張引用表各拿掉一次、拿掉 `FOR UPDATE`、拿掉 `ORDER BY`、拿掉筆數檢查、九句 DELETE 中八句各少一次、cart／collection 的 23503 不轉 404、409 與 404 路徑不 ROLLBACK、拿掉 `BEGIN`／`COMMIT`，每一項都被至少一支測試殺掉。

突變（`docs/reports/evidence/phase-6a/task-14-mutation.txt`「Fix round 5」）：拿掉預鎖的 `ORDER BY`（M22）10 次都紅（Seq Scan 依實體順序，ctid 前提成立時先鎖 X）；拿掉 `lines` 的 `ANY` 條件、把預鎖放到 `tour_base` 讀取之後，各自被上面的測試殺掉。預鎖移回 `cancelPendingOrders` 之前（M25）被 `::test_checkout_holds_no_tour_lock_while_waiting_for_orders` 殺掉（fix round 6：3 次皆紅，探針對購物車內的 tour 取 `FOR UPDATE NOWAIT` 失敗；fix round 5 時沒有測試能鑑別）。

## 已知問題（已解決）

**多個 cart 時，新增購物車與付款結算可能死結。** 已於 P5 解決：V6 補 `cart UNIQUE(user_id)`，每位會員至多一個 cart，新增購物車改 `INSERT … ON CONFLICT (user_id) DO NOTHING` 後再 `FOR UPDATE`；兩條路徑鎖的是同一列，不再有「各鎖一個、互等」的可能。

## 檢查結果

以字面順序檢查，有四處「後取較前順位的鎖」，分屬上方「已知例外」A 或 B，無環（另有兩處字面反向，見第 5、6 點）：
1. `reserveDiscount` coupon 路徑（`utils/trade.js:303` → `:342`）與 point 路徑（`:314` → `:342`、`controllers/checkout.js:215`、`:219`）：先鎖 `user_coupon`／`user_level`，之後寫本訂單的 `orders`／`order_item`。（例外 A）
2. 取消折扣（`controllers/discounts.js:126` → `:127`）：先動 `point_record`／`user_coupon`，再 UPDATE `orders`。（例外 A）
3. point 路徑先鎖 `user_level` 再碰本訂單的 `point_record`／`user_coupon`。（例外 B）
4. `expireIfOverdue`（`utils/trade.js:218` → `:219`）、`cancelPendingOrders`（`:234` → `:235`）與 `cancelOrder`（`:464` → `:465`）：先動 `point_record`／`user_coupon`（`releaseReservations`），再 UPDATE `orders`（`clearOrderDiscount`）。（例外 A：該 `orders` 列已被本交易 `FOR UPDATE`）

另有兩處字面上的反向（不是例外 A、B 的類型；取得 `tour` 之後的等待情形見 §15「`tour` 取鎖路徑清單」），第 7、8 點記錄 Task 16 已解決的兩項（原本是字面反向與已知缺口），第 9 點記錄 Task 16 新增的已知缺口：
5. 結帳在取得 `tour` 的預鎖（`controllers/checkout.js:51`）之後 INSERT `orders`（`:75`）與 `order_item`（`:83`）：`orders` 的順位在 `tour` 之前，字面上是反向。逐句的等待情形見 §15 清單第 2、4 列。
6. 加入購物車在 `cart_item` INSERT（`controllers/cart.js:53`，FK 檢查取 `tour` 的 KEY SHARE）之後 UPDATE `cart`（`recalcCartTotal`，`:58`）：`cart` 的順位在 `tour` 之前，字面上是反向。等待情形見 §15 清單第 3 列。

7. （已解決，Task 16）刪除商品原本先刪 `tour_detail`、`restaurant_business`、`restaurant_menu`、`restaurant`、`hotel_room`、`hotel`，再 `DELETE tour`，沒有 `BEGIN`，字面上子表列鎖在 `tour` 之前。現在 `BEGIN`（`controllers/product.js:1459`）之後第一句就是 `tour` 的 `FOR UPDATE`（`:1461`），之後才 DELETE `favorite`、`notification`、六張子表與 `tour`（`:1489-1497`），順序與規範順序一致；取得 `tour` 之後的等待見 §15 清單第 9 列與例外 2。
8. （已解決，Task 16；推定，沒有為此另寫測試）編輯與原刪除對 `hotel_room` 的取鎖順序缺口：原本編輯依請求順序逐筆 `FOR UPDATE`（`:1356`），原刪除對 `hotel_room` 是單句多列 DELETE 而且沒有先鎖 `tour`，兩邊順序可能不同。現在編輯在 `:1255` 取 `tour` 的 `FOR UPDATE`、刪除在 `:1461` 取同一個 `tour` 的 `FOR UPDATE`，兩者先在 `tour` 上互斥，不會同時進入同一間飯店的 `hotel_room`。編輯一側的排隊由 `tests/test_admin_products.py::test_patch_waits_on_tour_lock_then_succeeds` 涵蓋，刪除一側由 `tests/test_product_delete.py::test_cart_first_then_delete_is_409`（卡在 `tour` 的 `FOR UPDATE`）涵蓋；兩者互相的競爭沒有單獨的測試。
9. **已知缺口（推定，尚未重現，不寫測試）：`notification` 的多列單句互等**（Task 16 新增記錄）。刪除（`controllers/product.js:1490`）與 `controllers/admin.js:223`、`:247`、`controllers/promotion.js:113`、`:145` 這四句，任兩句對同一批 `notification` 列可能以相反順序取列鎖；不經過 `tour`，不屬於 `tour` 的字面順序問題。論證與範圍見 §15 例外 2 最後一個缺口項，本處不重述。

除上述之外沒有鎖順序反向。其他觀察：
- checkout 建單（第 1 節步驟 6、8）以不加鎖讀取碰 `cart_item`，不持任何列鎖，不能構成死結。
- 多 cart 的死結風險已由 V6 `UNIQUE(user_id)` 消除，見「已知問題（已解決）」。

## 對應的測試

總覽 repo `tests/`（以下皆已 grep 確認存在）。

鎖順序的決定性檢查（測試連線先鎖住 `cart`，請求必須卡在 `cart` 上，另一條連線 `NOWAIT` 鎖 `cart_item` 要成功；共用 helper `_assert_waits_on_cart_not_cart_item`）：
- `tests/test_trade_payment.py::test_cart_patch_locks_cart_before_cart_item`
- `tests/test_trade_payment.py::test_cart_delete_locks_cart_before_cart_item`
- `tests/test_trade_payment.py::test_settlement_locks_cart_before_cart_item`

併發與序列化：
- `tests/test_trade_payment.py::test_notify_concurrent_duplicates_settle_once`：重複 notify 併發，只結算一次
- `tests/test_trade_refund.py::test_concurrent_refunds_settle_once`：兩個退款併發，一個 200、一個 409
- `tests/test_trade_refund.py::test_refund_and_duplicate_notify_concurrently`：退款與重複 notify 併發，不 500、點數一致
- `tests/test_trade_checkout.py::test_create_order_concurrently_leaves_one_pending`：併發建單，只留一張未付款訂單（`user` 列鎖）
- `tests/test_trade_checkout.py::test_create_order_and_preview_points_concurrently_no_500`：建單與點數 preview 併發 8 輪，不死結
- `tests/test_trade_checkout.py::test_preview_same_coupon_concurrently_reserves_once`：先鎖住 `user_coupon` 列，兩張訂單的 preview 都卡在鎖上，放行後只有一個保留成功
- `tests/test_trade_cart.py::test_first_add_concurrently_creates_one_cart`（P5 Task 1）：同一會員首次加入購物車併發，只建出一個 cart（V6 `cart_user_id_key`＋`ON CONFLICT`；§9）
- `tests/test_member_notify.py::test_patch_concurrent_first_write_one_row`（P5 Task 6）：通知設定首次寫入併發，`auto_setting` 只有一列、不 500（`ON CONFLICT (user_id) DO UPDATE`；§10）
- `tests/test_member_favorites.py::test_concurrent_favorite_same_tour_returns_same_id`（P5 Task 7）：8 條執行緒同時收藏同一行程，只有 1 個 201、其餘 200、同一個 `favorite_id`、DB 1 列（§11）
- `tests/test_member_favorites.py::test_favorite_waits_on_uncommitted_insert_then_returns_same_id`（P5 Task 7，決定性）：另一條連線 INSERT 同一組 `(user_id, tour_id)` 但不提交，輪詢 `pg_stat_activity` 確認 POST 卡在鎖上，提交後回 200 與同一個 `favorite_id`（§11）
- `tests/test_admin_members.py::test_demoted_operator_blocked_inside_lock_is_403`（P6a Task 6，決定性）：holder 鎖住所有 admin 列，請求卡在鎖上，holder 降級操作者後提交，請求回 403（§12）
- `tests/test_admin_members.py::test_mutual_demotion_one_200_one_403`（P6a Task 6）：A、B 互相降級 8 輪，每輪一個 200、一個 403，恰一位仍是 admin（§12）
- `tests/test_admin_members.py::test_role_change_does_not_conflict_with_key_share_lock`（P6a Task 6 fix round 1）：holder 對 admin 列取 `FOR KEY SHARE` 不放，換角色請求仍回 200，證明鎖模式是 `FOR NO KEY UPDATE`（§12）
- `tests/test_admin_members.py::test_unbind_waits_for_reservation_then_409`（P6a Task 7，決定性）：holder 把券改成保留中不提交，解除綁定請求卡在 `FOR UPDATE`，提交後回 409、列仍在（§13）
- `tests/test_admin_members.py::test_unbind_row_deleted_while_waiting_is_404`（P6a Task 7 fix round 1，決定性）：holder 刪掉該列但不提交，解除綁定請求卡在 `FOR UPDATE`，放行後鎖內查無，回 404（§13）
- `tests/test_admin_members.py::test_target_is_locked_in_same_ordered_pass`（P6a Task 6 fix round 1，決定性）：holder 鎖較大 id 的 admin 列，請求卡住時較小 id 的目標列已被同一趟鎖住；測試先確認兩列的前提（較大 id 的 admin 的 `ctid` 在目標之前），Seq Scan 依實體順序會先掃到它，所以拿掉 `ORDER BY user_id` 必紅（§12）
- `tests/test_admin_products.py::test_patch_waits_on_tour_lock_then_succeeds`、`::test_patch_waits_on_hotel_room_lock_then_succeeds`（P6a Task 15，決定性：編輯卡在 `tour` 的 `FOR UPDATE`、`hotel_room` 的 `FOR UPDATE`，細節見 §15）
- `tests/test_admin_products.py::test_status_waits_on_tour_lock_then_succeeds`、`::test_status_waits_for_key_share_holder`、`::test_status_row_deleted_while_waiting_is_404_and_nothing_changes`、`::test_status_locks_tours_in_id_order`（P6a Task 14，決定性，見 §15）
- `tests/test_checkout_tour_lock.py::test_checkout_prelocks_tours_in_id_order_before_inserting_items`（P6a Task 14 fix round 4，決定性，見 §1、§15）
- `tests/test_checkout_tour_lock.py::test_checkout_returns_409_when_toggle_off_wins_the_prelock`（fix round 5，決定性：下架先到，結帳等預鎖後回 409、無新訂單）
- `tests/test_checkout_tour_lock.py::test_checkout_only_orders_prelocked_tours_when_cart_gains_item_meanwhile`（fix round 5，決定性：結帳卡在預鎖時加入購物車的行程不進訂單、仍留在購物車）
- `tests/test_checkout_tour_lock.py::test_checkout_and_multi_tour_status_toggle_concurrently_no_500`（fix round 4，Barrier 8 輪，不 500）
- `tests/test_product_delete.py::test_cart_first_then_delete_is_409`、`::test_delete_first_then_cart_is_404`、`::test_delete_first_then_favorite_is_404`（P6a Task 16，決定性：購物車先寫入則刪除卡在 `tour` 的 `FOR UPDATE` 後回 409；刪除先鎖住 `tour` 則購物車、收藏卡在 FK 檢查後回 404；見 §9、§11、§15）
- `tests/test_product_delete.py::test_delete_locks_tours_in_id_order`、`::test_delete_row_gone_while_waiting_is_404_and_nothing_changes`、`::test_delete_holds_tour_lock_while_deleting_children`（P6a Task 16，決定性，見 §15）
- `tests/test_product_delete.py::test_delete_deadlock_victim_rolls_back_connection`（P6a Task 16 fix round 1，決定性：刪除被選為死結受害者時 `catch` 內的 `ROLLBACK` 讓連線回到 pool 時不停在 `idle in transaction`，見 §15）
- `tests/test_order_cancel.py::test_cancel_waits_for_other_cancel_then_409`（P6a Task 12，決定性）：holder 扮演先到的取消，持有 `orders` 列鎖並改成 2 不提交，請求卡在 `lockOrder` 的 `FOR UPDATE`，提交後回 409（§14）
- `tests/test_order_cancel.py::test_concurrent_cancel_once`（P6a Task 12）：Barrier 兩個取消，一個 200、一個 409（§14）
- `tests/test_order_cancel.py::test_cancel_and_summary_no_deadlock`（P6a Task 12）：Barrier 取消與結帳摘要 8 輪，取消恆 200、摘要回 200、不死結（§14）
- `tests/test_order_cancel.py::test_cancel_after_attempt_deadline_then_notify_does_not_revive`（P6a Task 12 fix round 1，非併發：以資料庫時間倒撥造出「超過付款交易時限」的情境，之後的成功通知只記錄、訂單不復活，§14）

編輯與刪除的錯誤路徑（連線處理）：`tests/test_admin_products.py::_assert_no_open_tx` 與 `tests/test_product_delete.py` 的同名檢查在每個錯誤回應之後，用新連線對該 `tour` 做 `FOR UPDATE NOWAIT` 必須成功且沒有 `idle in transaction`；這些測試分散在 `test_patch_*`（房型屬別家、改名、同名、大小分類不符、子物件不符、子列不存在等）與 `test_delete_blocked_by`、`test_delete_row_gone_while_waiting_is_404_and_nothing_changes`，不逐一列名。`wait_until_blocked_by`、`blocked_queries`、`reversed_physical_order` 是 `tests/conftest.py` 的共用 helper（`wait_until_blocked_by` 的使用處：`test_admin_members.py`、`test_admin_products.py`、`test_checkout_tour_lock.py`、`test_order_cancel.py`、`test_product_delete.py`、`test_trade_payment.py`）。

已知缺口：`NOWAIT` 測試原本等待固定 1.5 秒，P5 Task 9 已改為輪詢 `pg_stat_activity` 確認請求正在等鎖（`tests/conftest.py::wait_until_blocked_by`，P6a Task 6 把 `test_trade_payment.py` 的私有版本合併進去）。`user_level` 路徑（point 例外）只有上面的 8 輪併發測試間接覆蓋，沒有決定性的鎖順序測試。

## 維護方式

- 行號會隨程式變動。每個 phase 的計畫第一步，用 `git -C backend rev-parse --short HEAD` 取得 backend 現況，逐條核對本文件的 `file:line`，並更新頂端的核對 commit。
- 新增或修改任何開交易並碰到上述表的路徑時，必須在本文件補上（或更新）一節：依序列出鎖哪些表、用什麼鎖、`file:line`，並確認符合規範順序；有例外就寫進「已知例外」並說明為什麼無環。
- 新增碰 `cart_item` 的交易，先鎖所屬 `cart`，並比照 `_assert_waits_on_cart_not_cart_item` 補一個決定性測試。
