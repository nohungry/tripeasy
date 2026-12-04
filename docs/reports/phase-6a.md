# Phase 6a：後台核心（權限矩陣、會員與角色、訂單管理與取消、商品管理、後台前端）
> 2026-12-03（**Step 5 已完成**：整條分支雙審的結論與 final fix round 見 §0「審查」列） · backend 分支 `phase-6a`（起點 `2271138`＝tag `phase-5`＝與 `main` 的 merge-base；最後 commit `fcf2ef5`；P6a 功能與 Task 19 的測試基準為 `1dfe631`） · frontend 分支 `phase-6a`（起點 `56c3a54`＝與 `dev` 的 merge-base；最後 commit `250b65e`；Task 19 的測試基準為 `93fe693`） · 總覽 分支 `phase-6a`（起點 `473cfbe`＝與 `main` 的 merge-base；測試相關的最後 commit `fb17c15`〔final fix round 2b 的測試修正〕；其後只有證據與文件 commit，最後為報告定稿 commit〔SHA 以 `git log` 為準〕） · 合併（2026-12-04，三個 repo 皆 fast-forward 並已推上遠端）：backend `main` 到 `fcf2ef5`、frontend `dev` 到 `250b65e`、總覽 `main` 到 `d248e7b` · tag：三個 repo 皆為 lightweight tag `phase-6a`，各自指向上述合併後的 commit · GitHub Actions（總覽 repo，workflow `ci`，2026-12-04）：`phase-6a` 分支 run 47247865601 success（1667 passed）、`main` run 47248940657 success（1667 passed）、tag `phase-6a` run 47248988934 success（1667 passed）
>
> 本報告依 `docs/superpowers/specs/2026-11-27-p6a-admin-core-design.md`（以下稱「spec」）與 `docs/reports/phase-5.md` 的格式撰寫，計畫見 `docs/superpowers/plans/2026-11-27-p6a-admin-core.md`（以下稱「計畫」）。引用一律以 commit hash、`檔案:行號`、evidence 檔名為出處；查不到的寫「未查證」。
>
> **起點的說明**：三個起點都以 `git merge-base` 實查（總覽 `git merge-base main phase-6a`＝`473cfbe`，backend `2271138`，frontend `56c3a54`），不是抄 ledger。總覽的 `phase-5` tag 指向 `04d1683`，backend 的 `phase-5` tag 指向 `2271138`、frontend 的指向 `56c3a54`（`git show-ref phase-5` 核對；以下查詢一律寫 `refs/tags/phase-5`）。
>
> **行號基準**：P6a 之前就存在的問題，「根因」的行號取自 backend／frontend 的 `phase-5` tag（`git show refs/tags/phase-5:src/...`，已逐一核對）；「修正」的行號取自 `phase-6a` 的最後 commit（backend `1dfe631`）。證據檔都在 `docs/reports/evidence/phase-6a/`（以下省略目錄），已去除絕對路徑。
>
> **資料來源**：P6a 的 SDD ledger（逐 Task 的派工、審查、裁決紀錄，存在 `.superpowers/sdd/2026-11-27-p6a-admin-core/`，該目錄被 git 忽略，不在 repo 內；以下稱「ledger」）、各 Task 的實作報告、三個 repo 的 `git log` 與上述 evidence。ledger 的紀錄有些在事後被更正（例如 Task 2 的 multipart 前提、Task 14 的鎖模式），本報告以最後有效的版本為準，並在該處註明。
>
> **SHA 的說明**：Task 2、Task 10、Task 14 各有一批 commit 為了修正署名或訊息被改寫過；本報告引用的 SHA 都是改寫後的現行值，已逐一以 `git merge-base --is-ancestor <sha> HEAD`（在各自的 repo）核對為 `phase-6a` 的祖先。

## 0. 摘要

P6a 的目標：讓後台可以由「不同職務的工作人員」從前端實際操作（管理商品、處理訂單、管理會員與角色），權限用一張「角色 × 功能」對照表定義，後端、前端選單、測試三者以同一張表為準；同時修掉商品後台 API 的一批既有錯誤，並收掉 P5 報告附錄 B 中屬於後台核心的待辦。

| 項目 | 結果 |
|---|---|
| 測試數量 | **959 passed、0 xfailed、0 skipped（P5 結束，`phase-5.md` §0）→ 1667 passed、0 xfailed、0 skipped**（final fix 之後的 Task 19 重跑；`tests/` 1463＋`e2e/` 204，後兩個數字是 `uv run pytest --collect-only -q tests` 與 `… e2e` 的收集數，合計等於實跑數；受測版本：總覽 `64a0685`、backend `fcf2ef5`、frontend `250b65e`）。淨增 708 個測試（`tests/` 844 → 1463、`e2e/` 115 → 204）。**乾淨環境（`down -v`）連跑兩次：第 1 次 1667 passed、pytest 報告 355.54s（外層牆鐘 400s）；第 2 次（保留 volume）1667 passed、pytest 報告 378.62s（外層牆鐘 386s）；皆 0 xfail／skip、exit 0**，原始輸出 [task-19-clean-ci-final.txt](evidence/phase-6a/task-19-clean-ci-final.txt)。歷史：final fix 之前的第一次 Task 19（總覽 `59f18ad`、backend `1dfe631`、frontend `93fe693`）為 1631 passed（`tests/` 1427＋`e2e/` 204），兩次連跑，輸出 [task-19-clean-ci.txt](evidence/phase-6a/task-19-clean-ci.txt)，見 §3.3 |
| xfail／skip | 皆為 0（P6a 沒有新增） |
| 新增 migration | `V7__p6a_roles.sql`：`user.role` 的 `user_role_check` 約束（五個角色值，加約束前預檢）；`V8__p6a_no_discount_null.sql`：`orders.discount_type` 的 `'none'` 轉 NULL（§1.1、§1.4） |
| 後端 | 單一權限來源 `utils/permissions.js`、`middlewares/requirePermission.js`，27 條既有後台路由由 `authRole('admin')` 改為權限守衛；新增 `GET /admin/orders`、`GET /admin/orders/:order_id`、`POST /admin/orders/:order_id/cancel`、`POST /user/orders/:order_id/cancel`、`POST /admin/product/images` 五支；換角色、解除綁定、取消訂單、商品上下架／編輯／刪除、結帳預鎖都改為有鎖順序的交易（`docs/lock-order.md` §12–§15）；商品後台 API 修掉 spec §6.1 的十二個錯誤 |
| 前端 | 後台獨立版面（`AdminLayout.vue`）、依權限的選單與路由守衛、Header 的工作人員入口；後台商品（列表、新增、編輯、批次上下架、刪除、圖片上傳）、訂單（列表、詳情、退款、取消）、會員（列表、詳情、換角色）三塊都是可操作的畫面；會員在「我的訂單」取消待付款訂單；會員中心側欄改 `router.push` |
| 審查 | Task 0–18 依計畫標記雙審（reviewer-opus＋reviewer-fable 平行、互不看對方結果），Task 3、19 單審；幾乎每個 Task 都有至少一輪修正（Task 14 共 8 輪，是鎖模式與結帳預鎖的取捨，見 §1.8、§1.14），逐 Task 的輪數見 §1.14。**整條分支雙審（Task 20 Step 5，reviewer-opus 與 reviewer-fable 平行、互不看對方結果）**：opus 為 Changes requested，唯一 Important 是 `keyword=%00` 在三支後台列表（members、orders 為 P6a 新增，product 為既有）實測皆回 500（PG 22021）；fable 為 Approved（0 Critical、0 Important），Minor 為 lock-order 行號與措辭、`middlewares/admin` 既有訊息含參數名、新增表單訊息、ROLLBACK 寫法、編輯不檢查標題重複、403 不重取 permissions、`Joi.uri` 不限 scheme、刪除行程不回收圖片；兩者無衝突。使用者裁決：keyword 現在修，其餘 Minor 同輪處理或列後續（B.2）。**final fix round**（總覽 `1c527e7` 紅、backend `29f1794`、frontend `250b65e`、總覽 docs commit；其雙審結論：reviewer-opus 實測 `/admin/product` 的 `country`、`region` 遇 NUL 仍回 500，另有 B.2 #13、#20 與行號基準的文件問題，因此有 round 2）：後台三支列表的 `keyword` 拒絕控制字元（回 400）、刪除未使用的 `AdminPlaceholderPage.vue`、lock-order 與契約行號更新；修後的 `tests` 1445 passed（`1c527e7` 新增 18 筆）。**final fix round 2**（總覽 `e729da1` 紅、backend `fcf2ef5`、總覽 docs commit）：`/admin/product` 的 `country`、`region` 也拒絕控制字元（回 400），並釘住 keyword 首尾 `%0a`／`%09` 先 trim 回 200；修後的 `tests` 1463 passed、`e2e` 204 passed。**round 2b**（總覽 `fb17c15` 測試修正：後台商品列表 `country`／`region` 正常值回 200；`64a0685` 文件：更正報告 B.2 #13／#20／#26 與測試數 1463）。**範圍複審**：final fix round 2 由 reviewer-opus 做範圍複審，結論 Approved。**final fix 之後的 Task 19**：乾淨環境（`down -v`）連跑兩次皆 1667 passed、exit 0（受測版本總覽 `64a0685`、backend `fcf2ef5`、frontend `250b65e`），見本表「測試數量」列與 §3.3 |
| 已知限制 | P6b 範圍與 `p6b=True` 的矩陣格（現為 0 格）、P6a 後續事項（後端／前端的既有行為問題）、契約其餘段落的行號為 P1 當時的值，見附錄 B |

**修了幾個 bug**：§1.8 的 spec §6.1 十二個商品後台錯誤（含 PATCH 每次編輯都下架）、§1.2 換角色的 admin 歸零與併發、§1.3 解除綁定會刪掉保留中的券、§1.4 無折扣兩種寫法、§1.5 會員訂單列表總數與資料分屬兩個查詢、§1.9 刪除商品沒有交易且與購物車、收藏的競爭回 500。審查另外抓到由 P6a 自己新寫的程式或文件引入的缺陷（換角色的死鎖、結帳預鎖造成的四方環、編輯商品的錯誤路徑連線洩漏、圖片檔名截斷的 O(n²)、後台編輯 seed 的 food／hotel 行程回 400 等，見 §1.14）。

## 1. 問題與修正

每項格式：現象 → 根因（行號）→ 紅燈 evidence → 修正 → 綠燈。「紅燈 commit」是總覽 repo 的 hash，「修正」是 backend／frontend 的 hash。

**先讀這段：紅燈 evidence 的限制**。逐項核對 evidence 與 ledger 後，有幾處紅燈不是「各自獨立、因該 bug 而失敗」，如實記錄，不美化：
- **一開始就綠的回歸測試**（commit 訊息或 Task 報告有註明，不是失敗證明）：Task 7 補的 `test_unbind_unused_status_with_order_id_is_409`、`test_unbind_row_deleted_while_waiting_is_404` 等（`3658a49`，訊息標「回歸測試，現行程式直接綠」）；Task 12 的邊界測試（`9a0e0c9`）；Task 14 紅燈 commit（`f72ffa4`）內有 5 支一開始就綠，commit 訊息沒有註明（Task 14 report 記錄，不改寫歷史）；Task 14 的 `test_checkout_empty_cart_400_rolls_back_cancelled_pending_order`、`test_checkout_and_multi_tour_status_toggle_concurrently_no_500`（紅燈階段未觀察到 40P01，標回歸）；Task 16 的 `test_delete_deadlock_victim_rolls_back_connection` 在 fix round 1 補上並以突變驗證。
- **有些紅燈停在 400 語系必填之類的外圍錯誤**（例如 Task 5 的 13 個紅燈多數紅在驗證訊息），個別功能的鑑別力由修正輪的突變驗證補上（[task-5-mutation.txt](evidence/phase-6a/task-5-mutation.txt) 的 a／b／c／d 四項：拿掉 `user_id` tie-break、`escapeLike`、`role` 條件、反斜線跳脫，各有對應測試轉紅）。
- **紅燈 commit 之後又修改測試的**：Task 5（`05d854c`：測試取回應欄位 `data` 而非 `dbdata`）、Task 8（`1c15116`：build 測試的 orders regex 與 seed 餘額預期）、Task 9（`a96d81d`：詳情 404 輪改為獨立頁面載入並等回應）、Task 10（`52be54f`）、Task 11（`4ed82af`、`94f400c`、`3265799`）、Task 12（`9a0e0c9`、`a6513d1`）、Task 13（`e8ee381`、`225803b`）、Task 14（`c75c77b`、`995910e`、`8317c79`、`5f6c63d`、`e60d089`、`307f0d8`）、Task 15（`d93e1a4`、`73f49d1`、`230707a`）。commit 訊息都標「測試修正」或「測試補強」；都不是為了讓測試通過而放寬斷言（各輪的審查意見與修正理由見 Task 報告）。

### 1.1 權限單一來源：`user.role` 沒有約束、後台只認 `authRole('admin')`（spec §2、§3；Task 1、2、3）

**現象**：後台 27 條路由全部以 `authRole('admin')` 把關，系統只有 `admin`／`User` 兩種角色；`user.role` 在 DB 沒有約束（P3 C4）；登入回應沒有角色與權限，前端無從依權限顯示選單。
**根因**（backend `2271138`＝tag `phase-5`）：`routes/admin.js` 的 `:11`、`:17`、`:26`、`:35`、`:41`、`:44`、`:47`、`:50`、`:56`、`:65`、`:74`（11 條）、`routes/coupons.js` 7 條、`routes/product_admin.js` 6 條（`:15` 是註解）、`routes/promotions.js` 3 條，共 27 支（Task 0 (a) 以 grep 核對，28 行含 1 行註解）；沒有 role 約束的 migration。
**紅燈**：[task-1-red.txt](evidence/phase-6a/task-1-red.txt)（總覽 `fbd3f1a`，10 failed、47 passed：角色 CHECK、五種角色可指派、預期權限表）；[task-2-red.txt](evidence/phase-6a/task-2-red.txt)（`3676d74`，權限矩陣 27 支端點 × 5 角色，37 failed、167 passed）；[task-2-fix1-red.txt](evidence/phase-6a/task-2-fix1-red.txt)（`c1fddc0`，覆蓋測試比對每支 `/admin` 路由實際掛的權限字串）；[task-3-red.txt](evidence/phase-6a/task-3-red.txt)（`2f6dc57`，12 failed、41 passed：登入與登入狀態回傳 `role`、`permissions`）。
**修正**：backend `02be997`：`utils/permissions.js`（角色→權限，spec §2.2 逐字）、`V7__p6a_roles.sql`（`user_role_check`，加約束前以 `DO $$` 預檢，有清單外的值就中止並列出，不自動改）；`7070473`、`a953607`：`middlewares/requirePermission.js` 取代 27 處 `authRole('admin')`，並把 `perms` 掛在回傳的 middleware 上供覆蓋測試比對；`dbbad4d`：Email 登入、Google 登入、`login/status` 三個入口的 `user` 物件加 `role` 與 `permissions`。`authRole('User')` 的會員端路由不改，三種工作人員角色打會員端 API 一律 403。
**綠燈**：權限矩陣 155 格＋31 個無 token 案例（§2）；`tests/test_permissions.py` 22 個；`test_staff_roles_rejected_by_member_apis` 18 個；覆蓋測試 `test_matrix_covers_every_admin_route` 以 Node 讀 router 的 `.stack`，任何新後台路由沒進 `ENDPOINTS` 就紅。
**順帶**：Task 2 的上傳守衛測試（未授權角色打 `POST /product/add`、`/product/images` 帶檔案，回 403 且儲存區沒有新檔案，spec §9.1）初版的 `product.add` 探測用 `data=`，實際送出的是 urlencoded 而非 multipart，fix round 1 更正為 `files=`（`5fc70ba`，`4a4cbbd` 同步更正計畫的端點表）；證據 [task-2-fix1-multipart.txt](evidence/phase-6a/task-2-fix1-multipart.txt)、[task-2-fix1-upload-guard.txt](evidence/phase-6a/task-2-fix1-upload-guard.txt)。

### 1.2 換角色：沒有交易、可以改自己、admin 可歸零（spec §4.2、§13 第 1、10 點；Task 6）

**現象**：`PATCH /admin/members/roles` 以 `Promise.all` 逐筆 UPDATE，沒有交易；可以改自己的角色；同時有兩位 admin 互相降級時沒有任何保護。
**根因**（backend `phase-5`）：`controllers/admin.js:55-64`（`patch_userPurview`），`:62` 的 `UPDATE public."user" SET role = $1 WHERE user_id = $2` 放在 `Promise.all`（`:64`）內。
**紅燈**：[task-6-red.txt](evidence/phase-6a/task-6-red.txt)（總覽 `e42cede`，全檔 4 failed、98 passed；`test_demoted_operator_blocked_inside_lock_is_403` 10 次重跑 10/10 紅、`test_mutual_demotion_one_200_one_403` 另 10 次重跑）。
**修正**：backend `f34e153`：單一交易，不能改自己（400 `不能修改自己的角色`），鎖內確認操作者仍是 admin（否則 403）；因此 spec 原本的「只剩一位 admin → 409」分支刪除（spec §13 第 1 點，計畫發現 P1）。審查發現兩種死鎖（三方交錯；`controllers/coupon.js:209-214` 的多列 FK INSERT 與 admin 列 `FOR UPDATE` 互卡），使用者裁決改鎖法：backend `9eef693` 改為 `WHERE role = 'admin' OR user_id = ANY(目標) ORDER BY user_id FOR NO KEY UPDATE` 一趟鎖完，並把 `user_ids` 在驗證層正規化為小寫標準 UUID（避免「不能改自己」的字串比對被大小寫、大括號、無連字號繞過）。現行 `utils/roles.js:10`、`:13-18`、`:19-23`、`:25-29`（`docs/lock-order.md` §12）。
**綠燈**：[task-6-red-fix1.txt](evidence/phase-6a/task-6-red-fix1.txt)（鎖模式測試 10/10 紅→綠；突變：改回 `FOR UPDATE` → 鎖模式測試紅；全套 1089 passed）、[task-6-red-fix2.txt](evidence/phase-6a/task-6-red-fix2.txt)（拿掉 `ORDER BY user_id` 的突變 10/10 紅、還原 10/10 綠，含 ctid 前提）。

### 1.3 解除優惠券綁定會刪掉保留中的券（spec §8 第 3 點、§13 第 6 點；Task 7）

**現象**：`DELETE /admin/members/:user_id/coupons/unbind` 是單一 `DELETE`，不管券是未使用、保留中或已使用都刪（P5 附錄 B.2）。
**根因**（backend `phase-5`）：`controllers/admin.js:268-275`，`delete from public."user_coupon" where user_id = $1 and coupon_id = $2`。
**紅燈**：[task-7-red.txt](evidence/phase-6a/task-7-red.txt)（總覽 `48c5295`，3 failed、1 passed）；[task-7-repeat10.txt](evidence/phase-6a/task-7-repeat10.txt)（holder 測試 10/10）。
**修正**：backend `7fdb116`：交易內先對該列 `FOR UPDATE`（`user_coupon` 有 `UNIQUE (user_id, coupon_id)`，V1 `:420`，至多一列；計畫發現 P7 更正了起草時「沒有唯一約束」的誤判），`status = 0` 且 `order_id IS NULL` 才刪，否則 409 `只能解除未使用的優惠券`；現行 `controllers/admin.js:294-329`（`docs/lock-order.md` §13）。
**綠燈**：holder 決定性測試（`test_unbind_waits_for_reservation_then_409`、`test_unbind_row_deleted_while_waiting_is_404`）；突變 [task-7-mutation.txt](evidence/phase-6a/task-7-mutation.txt) M1、M3（拿掉 `order_id` 條件，補回歸測試後被殺）、M5 皆被殺。

### 1.4 「無折扣」有 NULL 與 `'none'` 兩種寫法（spec §8 第 2 點、§13 第 2 點；Task 8、10）

**現象**：`orders.discount_type` 無折扣時有的寫 NULL（`clearOrderDiscount`）、有的寫 `'none'`；seed 的 `extra_seed.sql` 有 13 筆 `'none'`。
**根因**（backend `phase-5`）：寫入點 `controllers/discounts.js:128` 與 `utils/trade.js:344`（`reserveDiscount`，以 `type` 寫入）；seed 來源 `db/seed-build/extra_seed.sql`；Flyway 先跑 versioned 再跑 `R__seed`，所以 V7 的轉換碰不到乾淨 volume 的 seed（計畫發現 P2，因此拆成 V8 並把 seed 來源一併改掉）。
**紅燈**：[task-8-red.txt](evidence/phase-6a/task-8-red.txt)（總覽 `8814cb1`，11 failed、83 passed：seed 新增三個工作人員帳號與無折扣 NULL）、[task-10-red.txt](evidence/phase-6a/task-10-red.txt)（`a44d847`，8 failed、102 passed）。
**修正**：總覽 `c51d693`（seed 來源 `extra_seed.sql`、`build_seed.py`、`R__seed.sql`：三個工作人員帳號、13 筆 `'none'` 改 NULL）；backend `6ae5f20`：`V8__p6a_no_discount_null.sql`、兩個寫入點寫 NULL。`computePayable` 輸出的 `discount_type: 'none'` 不變；`GET /user/checkout/summary/:order_id` 的 `discount.type` 原本回 `'none'` 的情境改回 `null`（spec §13 第 2 點，既有測試已斷言 `null`）。
**綠燈**：`test_no_none_discount_type_in_db`（兩個不同使用者各走一條寫入路徑再查整張表）、`test_refunded_order_without_discount_reports_none_and_db_null`；突變 [task-10-mutation.txt](evidence/phase-6a/task-10-mutation.txt)。**本階段唯一一次開發中 `down -v`** 由使用者在 Task 8 執行（2026-12-01，ledger）。

### 1.5 後台會員列表與會員訂單列表：總數與資料不同快照（spec §4.1、§8 第 4 點、§13 第 7 點；Task 5、11）

**現象**：`GET /admin/members` 只回 `user_id`、`name`、`email`，沒有角色與總數，沒有搜尋；P5 的會員訂單列表以兩個查詢取資料與總數。
**根因**（backend `phase-5`）：`controllers/admin.js:7`（`get_userinfo`）；`controllers/orders.js:57`（`ORDER BY o.created_at DESC, o.order_id`，tie-break 已存在，計畫發現 P6 更正了 spec 的現況描述）、`:61`（`SELECT COUNT(*)` 另一個查詢）、`:115`（付款紀錄 `ORDER BY p.created_at DESC` 沒有 tie-break）。
**紅燈**：[task-5-red.txt](evidence/phase-6a/task-5-red.txt)（總覽 `514dbcd`，13 failed、219 passed）；[task-11-red.txt](evidence/phase-6a/task-11-red.txt)（`4dcf337`，39 failed、250 passed；付款紀錄 tie-break 連跑 10 次皆紅）。
**修正**：backend `bc1feaa`：回 `{ data, total }`，每筆含 `role`、`created_at`，`keyword`（姓名或 email，`escapeLike` 跳脫 `%`、`_`、`\`）與 `role` 篩選，`page`／`limit`／`lang` 選填，一次查詢取資料與總數（`WITH filtered … LEFT JOIN LATERAL …`，spec 共用約定的 SQL 形狀），排序 `created_at DESC, user_id`；backend `5bfa500`、`7aa8f2f`：後台訂單列表與詳情（`utils/orderRead.js` 共用），會員訂單列表改同一寫法，付款紀錄加 `p.payment_id` tie-break。
**綠燈**：突變 [task-5-mutation.txt](evidence/phase-6a/task-5-mutation.txt)（a／b／c／d）、[task-11-mutation.txt](evidence/phase-6a/task-11-mutation.txt)（含 M3b 會員列表 tie-break 存活後補測試而被殺）。已知缺口：已退款的優惠券訂單，後台詳情的 `discount.coupon` 為 null（spec §13 第 11 點，`test_admin_order_detail_refunded_coupon_is_null_known_gap` 鎖定現況）。

### 1.6 手動取消待付款訂單（spec §5.2、§8 第 1、5 點、§9.3；Task 12、13）

**現象**：系統沒有取消訂單的 API（P5 附錄 B.0）；取消路徑（新單取消舊單、逾時）的點數與券釋放沒有測試（P5 附錄 B.2）。
**根因**：功能缺口；取消只存在於 `utils/trade.js` 的 `cancelPendingOrders`（`:225-235`）與 `expireIfOverdue`（`:210-221`），沒有 HTTP 入口。
**紅燈**：[task-12-red.txt](evidence/phase-6a/task-12-red.txt)（總覽 `58d0ff0`，39 failed、239 passed；併發三支各連跑 10 次皆紅）；前端 [task-13-red.txt](evidence/phase-6a/task-13-red.txt)（`4f6e77b`，16 failed、48 passed：後台訂單頁、會員取消、側欄上一頁）。
**修正**：backend `d52ace0`：`utils/trade.js:453-467` 的 `cancelOrder(client, orderId, userId)`（會員端傳 `req.user.id`，後台傳 `null`），`POST /user/orders/:order_id/cancel`（`controllers/orders.js:115`）與 `POST /admin/orders/:order_id/cancel`（`controllers/admin.js:359`，權限 `order:cancel`）；只有 -1、0 可取消，其餘 409 `只有待付款的訂單可以取消`；剛好逾時 → 轉 4 並 COMMIT 後回 409 `訂單已逾時`；付款進行中 → 409 `付款處理中，請稍後再試`；取消後釋放保留的點數、券，折扣欄位清為 NULL；上鎖順序只鎖 `orders`，其後的寫入屬例外 A（`docs/lock-order.md` §14）。frontend `8a7e14e`：會員「我的訂單」取消按鈕（確認對話框、防連點）、後台訂單詳情的取消與退款按鈕依權限與狀態顯示、會員中心側欄 `router.replace` 改 `router.push`（phase-5 的 `userprofilePage.vue:522` → 現行 `:534`，spec §8 第 6 點）。
**綠燈**：[task-12-green-repeat10.txt](evidence/phase-6a/task-12-green-repeat10.txt)（併發三支各連跑 10 次皆綠）；突變 [task-12-mutation.txt](evidence/phase-6a/task-12-mutation.txt)、[task-13-mutation.txt](evidence/phase-6a/task-13-mutation.txt)。付款成功通知打到已取消訂單：沿用 P4 的「非待付款訂單的通知只記錄」，`test_cancel_after_attempt_deadline_then_notify_does_not_revive` 補了「超過付款交易時限仍可取消、之後的成功通知只記錄」的邊界。

### 1.7 後台訂單列表與詳情（spec §5.1；Task 11、13）

**現象**：後台沒有訂單列表與詳情。**根因**：功能缺口（退款端點存在，沒有查詢端點）。
**紅燈與修正**：見 §1.5（`4dcf337`、backend `5bfa500`、`7aa8f2f`）；前端 `8a7e14e`（列表篩選、分頁、詳情）。列表每筆帶訂單編號、會員姓名與 email、建立時間、應付金額（取自 `utils/trade.js::computePayable`，GC12）、狀態、是否逾時（`now()` 計算、不寫入）、第一個商品名稱（可能為 NULL）；日期篩選以 `Asia/Taipei` 的日曆日為準（`(<欄位> AT TIME ZONE 'Asia/Taipei')::date`）。
**已知缺口**：列表的「已逾時」篩選只含已結轉的訂單（spec §13 第 12 點，P6b）；已退款券訂單詳情的 `discount.coupon` 為 null（spec §13 第 11 點）。

### 1.8 商品後台 API：spec §6.1 的十二個錯誤（Task 14、15、17；前端 Task 18）

這一組的現象多半不是使用者通報，而是 spec 起草時讀碼推定的缺陷，由 Task 0 的查證（`task-0-verify.txt`）確認讀碼屬實後排入計畫。紅燈 evidence：Task 14 [task-14-red.txt](evidence/phase-6a/task-14-red.txt)（總覽 `f72ffa4`，17 failed、41 passed）；Task 15 [task-15-red.txt](evidence/phase-6a/task-15-red.txt)（`09a331a`，50 failed、285 passed）；Task 17 [task-17-red.txt](evidence/phase-6a/task-17-red.txt)（`1f754a5`，18 failed、219 passed）。「根因」行號為 backend `phase-5`，「修正」行號為 `1dfe631`；「綠燈」只列代表性的測試名稱（`tests/test_admin_products.py`，行號為現行檔案）。

| # | spec §6.1 的錯誤 | 根因（`phase-5`） | 修正（`1dfe631`） | 綠燈 |
|---|---|---|---|---|
| 1 | PATCH 每次編輯都把行程下架 | `controllers/product.js:1231`：`setValues` 的 status 寫死 `'2'` | 編輯不再寫 `status`（`UPDATE tour` 在 `:1270`，body 帶 `product_status` 回 400），上下架只走 PATCH `/status`（`c5caa06`） | `test_patch_keeps_status`（`:578`）、`test_patch_rejects_status_field`（`:590`） |
| 2 | 餐廳營業時間：沒有 await、同一天多個時段互相覆蓋、不能新增或刪除時段 | `:1290-1297`：`times.map` 內 `pool.query` 沒有 `await`／`return`，以 `week` 為條件逐筆 UPDATE | 整份取代（`DELETE` `:1313`＋逐筆 `INSERT` `:1316`，同一交易）；格式只收 Monday–Sunday 七個英文全名、`HH:MM~HH:MM` 補零、多段以 `, ` 串接、`00:00` 可當結束（spec §13 第 15 點 (a)；Task 15 實作時現有格式與計畫不符而 BLOCKED，主對話裁決接受現有 seed 格式，見 §1.14） | `test_patch_replaces_business_hours`（`:603`）、`test_patch_hours_accept_multi_slot_and_midnight`、`test_patch_rejects_bad_business_hours`／`_bad_week`、`test_patch_hours_order_in_get_follows_time_not_request` |
| 3 | 房型 UPDATE 沒有 `WHERE` 房型編號，同一飯店所有房型被寫成同一組值；`map` 沒有回傳值，`rowCount` 判斷無效 | `:1322-1327`：`WHERE hotel_id = $1`，`roomUpdateRepo.rowCount` 為 undefined | 帶 `hotel_room_id` 的依 `WHERE hotel_room_id = $1 AND hotel_id = $2` 更新（`:1366`），不帶的新增（`:1376`）；房型不屬於該飯店 404 `查無此房型` | `test_patch_updates_only_target_room`（`:732`）、`test_patch_room_of_other_hotel_is_404_and_rolls_back` |
| 4 | 房型欄位對調（`capacity` 收到數量、`room_count` 收到人數） | `:1326`：參數順序 `room.quantity, room.capacity` 對應 SQL 的 `capacity = $3, room_count = $4` | 同 #3 的 UPDATE，參數依 POST 欄位名 | `test_patch_room_capacity_and_count_not_swapped`（`:747`） |
| 5 | POST 與 PATCH 房型欄位名不一致 | POST：`title／capacity／room_count／image／image_desc`；PATCH：`name／quantity／capacity／image_url／description`（`:1326`） | PATCH body 整個改用 POST 的欄位名（扁平 `product_*`＋`product_detail`／`product_restaurant`／`product_hotel`，圖片為網址，spec §13 第 3 點）；`product_type`／`product_item` 不可修改（400） | `test_patch_round_trip_from_detail`（`:974`）、`test_patch_round_trip_from_seed_food_tour_copy`、`test_patch_change_item_or_type_is_400` |
| 6 | 菜單只有 POST 會寫入，GET 與 PATCH 都不讀寫 | phase-5 的 PATCH 沒有 `restaurant_menu`；POST 的菜單 INSERT 從 `:725` 起 | PATCH 整份取代菜單（`DELETE` `:1321`＋`INSERT` `:1324`）；GET 詳情補菜單與 `hotel_room_id`（`get_tourDetail`，菜單 `:1183`、房型 `:1212`） | `test_detail_has_menu_and_room_ids`（`:388`）、`test_patch_replaces_menu`（`:675`）、`test_patch_menu_order_follows_request` |
| 7 | 詳情的 `food.link_url` 讀不存在的 `restaurant.web_url` | `:1151` | 改讀 `website_url`（`:1161`） | `test_detail_food_link_url`（`:380`） |
| 8 | PATCH 結尾少了 else、某些情況不回應；`tour_product` 缺少時直接 500 | `:1334` 只有 `if (updateStatus === 1)`；`:1341-1345` 的 catch 是唯一其他出口 | 驗證層（`product_Validator.js` 的 `updateProductSchema`）擋掉缺欄位與型別錯誤；controller 的 `finish`（`:1244`）統一回應與 ROLLBACK；錯誤路徑的連線不洩漏（Task 15 fix round 1，`_assert_no_open_tx`） | `test_patch_missing_body_is_400`（`:853`）、`test_patch_unknown_tour_is_404`、`test_patch_missing_sub_row_is_404_and_rolls_back` |
| 9 | PATCH `/status` 沒有交易（`Promise.all`），上架和下架都回「上架成功」 | `:1349-1370`：逐筆 `pool.query`＋固定訊息 `'上架成功'`（`:1363`） | 單一交易，`SELECT … ORDER BY tour_id FOR UPDATE`（`:1415`）鎖定後比對筆數（少於 id 數回 404），`UPDATE tour SET status, updated_at`（`:1424`）；訊息依狀態（`上架成功`／`下架成功`） | `test_status_unpublish_message`（`:189`）、`test_status_publish_message`、`test_status_updates_all_rows_in_one_transaction`、`test_status_waits_on_tour_lock_then_succeeds` 等四支 holder 測試 |
| 10 | DELETE 沒有交易；沒有子表的行程沒被刪卻回 200；FK 失敗時前面已提交的刪除無法回滾 | `:1373` 起：每個子表各自 `pool.query` 的 `DELETE`，沒有 `BEGIN` | 見 §1.9 | 見 §1.9 |
| 11 | 圖片上傳中介層的檔案數上限註解（7）和實際設定（15）不一致 | `middlewares/product/index.js:17`：`files: 15  // 最多7張圖片`，而 `/add` 實際需要 10 個欄位 | `files: 10`（`:17`，一次最多 10 張：`/add` 的十個欄位各一張、`/images` 最多 10 張） | `test_add_product_extra_file_is_400`（`:1923`），見 §1.10 |
| 12 | GET 列表的 `create_date` 以 timestamp 等值比對，幾乎查不到 | `:1066-1069`：`"建立時間" = $n` | 以台北日曆日比對：`("建立時間" AT TIME ZONE 'Asia/Taipei')::date = $n::date`（`:1070`） | `test_list_create_date_matches_day`（`:95`）、`test_admin_products_create_date_uses_taipei_day`（`:109`） |

列表另外補了 `total`、`created_at DESC, 旅遊編號` tie-break、資料與總數同一個查詢（spec §6.4；`test_list_has_total_and_stable_order`、`test_admin_products_page_past_end_keeps_total`），`limit` 預設 10、上限 50，`keyword` 上限 100（spec §13 第 13 點）。

**編輯的補充規則**（spec §13 第 15 點，Task 15 與其三輪修正）：既有房型的名稱不可修改（400 `既有房型的名稱不可修改`，因為 `cart_item.room_type`、`order_item.room_type` 以文字對應 `hotel_room.title` 計算空房，計畫發現 P4）；同一飯店的房型名稱不可重複（使用者裁決，含同一次請求內新增的）；travel 的天數至少 1、food／hotel／spot 可為 0（使用者裁決，POST 與 PATCH 不對稱是刻意的，seed 的 food／hotel／spot 行程 `days` 為 0）；價格限整數、字串長度與整數上限依資料表欄位（編輯與新增共用，訊息為中文、不帶參數名）；`tour_status` 不再接受空字串（原本通過驗證、寫入 SMALLINT 時回 500）。
**上下架與結帳預鎖的鎖模式取捨**（使用者 2026-12-02 裁決，Task 14 共 8 輪）：Task 14 一度改為 `FOR NO KEY UPDATE`（`6b17530` 之前，避免與子表 FK 檢查的 `FOR KEY SHARE` 互卡），使用者裁決改回原計畫的 `FOR UPDATE`；改回後查證成立的死鎖（多筆上下架與結帳 `order_item` 逐筆 INSERT 的 FK KEY SHARE 順序相反，40P01，[task-14-red-checkout-lock.txt](evidence/phase-6a/task-14-red-checkout-lock.txt)）使用者裁決在結帳建單前依 `tour_id` 預鎖（backend `a7477bf`）；審查再發現預鎖放在取消舊單之前會與加入購物車、notify、上下架組成四方環，`98d7d0c` 把預鎖移到 `cancelPendingOrders` 之後（取鎖順序 `user → orders → tour`），`lines` 另限制在預鎖過的行程。細節與論證見 `docs/lock-order.md` §1、§15、spec §13 第 13、14 點；對外行為：下架與結帳競爭時，舊版可能在下架之後照樣建單，現在回 409 `購物車中有已下架或已過出發日的項目，請移除後再結帳`。

### 1.9 刪除商品：沒有交易、與購物車和收藏的競爭回 500（spec §6.3、§13 第 5 點；Task 16）

**現象**：DELETE 逐表刪除沒有交易；有訂單或購物車引用的行程刪除時 FK 失敗，前面的刪除已提交；加入購物車、收藏與刪除競爭時回 500（23503）。
**根因**（backend `phase-5`）：`controllers/product.js:1373`（`delete_tourProduct`）起每個子表各自一次 `pool.query`；`controllers/cart.js`、`controllers/collection.js` 的 `catch` 不處理 23503。
**紅燈**：[task-16-red.txt](evidence/phase-6a/task-16-red.txt)（總覽 `7fb6dc2`，20 failed、8 passed；併發三支 `test_cart_first_then_delete_is_409`、`test_delete_first_then_cart_is_404`、`test_delete_first_then_favorite_is_404` 各連跑 10 次皆紅）；fix round 1 [task-16-fix1-red.txt](evidence/phase-6a/task-16-fix1-red.txt)（`af1c8b3`）。
**修正**：backend `135fa75`、`991d10b`：單一交易，`BEGIN`（`:1459`）→ `SELECT … ORDER BY tour_id FOR UPDATE`（`:1460-1463`，連線上第一個鎖）→ 鎖到的列數不足回 404 → 對 `order_item`、`cart_item`、`review`、`hidden_play` 各一句不加鎖的引用檢查（`:1473-1476`），命中則 `ROLLBACK`、409 `行程已被訂單、購物車、評論或秘境分享引用，請改用下架`，`data.blocked` 列出被擋的 `tour_id` 與原因 → 九句 DELETE（`favorite`、`notification`、`tour_detail`、`restaurant_business`、`restaurant_menu`、`restaurant`、`hotel_room`、`hotel`、`tour`，`:1489-1497`）→ `COMMIT`（`:1502`）。`controllers/cart.js:75-80` 與 `controllers/collection.js:103-107` 的 `catch` 遇 23503 轉 404 `查無此旅遊項目`（購物車先 `ROLLBACK`）。`utils/resStatus.js` 的 409 回應改為可帶 `dbdata`（計畫外的偏離，見 §1.14）。
**綠燈**：[task-16-green.txt](evidence/phase-6a/task-16-green.txt)、[task-16-fix1-green.txt](evidence/phase-6a/task-16-fix1-green.txt)；突變 [task-16-mutation.txt](evidence/phase-6a/task-16-mutation.txt)（22 個，含拿掉 `BEGIN`／`COMMIT`、拿掉 `FOR UPDATE`、拿掉 `ORDER BY`、拿掉筆數檢查、四張引用表各拿掉一次）。`test_delete_tour_releases_db_connection` 同時改為斷言行程真的不見（GC17，見 §1.13）。

### 1.10 圖片上傳 API（spec §6.5；Task 17）

**現象**：編輯頁只收圖片網址，沒有獨立的上傳端點。**根因**：功能缺口。
**紅燈**：[task-17-red.txt](evidence/phase-6a/task-17-red.txt)（總覽 `1f754a5`，18 failed、219 passed）；fix round 1 [task-17-fix1-red.txt](evidence/phase-6a/task-17-fix1-red.txt)（`bb02f86`，20 failed、23 passed）；fix round 2 [task-17-fix2-red.txt](evidence/phase-6a/task-17-fix2-red.txt)（`b9334f0`，5 failed、265 passed）。
**修正**：backend `ba7e7f6`：`POST /admin/product/images`（欄位 `images`、最多 10 張、每張 5MB），回 201 `[{ url }]`；順序 `auth → requirePermission → 上傳 → controller`；`e37b587`：儲存 key `products/images/<ISO 時間>-<序號>-<清理後的原檔名>`（序號為本次請求的索引，使用者裁決加入以避免同一請求內同名同毫秒覆蓋）、格式錯誤（缺 boundary、body 被截斷）回 400 `上傳資料格式不正確`、失敗時回收已上傳的檔、中文檔名由 latin1 還原；`1dfe631`：檔名截斷改為線性（`fitUploadName`，原為 O(n²)：審查實測約 16KB 的檔名單張約 0.85 秒、可卡住 event loop，數字出自 ledger，不在 evidence 檔內；`test_fit_upload_name_is_linear_for_16000_char_name` 守住；突變證據 [task-17-mutation.txt](evidence/phase-6a/task-17-mutation.txt)）、清理 C1 與雙向控制字元、`multipart/mixed` 等非 form-data 子型別回 400。
**綠燈**：[task-17-green.txt](evidence/phase-6a/task-17-green.txt)、[task-17-fix1-green.txt](evidence/phase-6a/task-17-fix1-green.txt)、[task-17-fix2-green.txt](evidence/phase-6a/task-17-fix2-green.txt)；突變 F1–F7、G1–G6。
**已知限制**：跨請求同一毫秒的同名檔仍會覆蓋（序號只限同一請求）；上傳後 POST／PATCH 失敗時已上傳的檔不回收（沒有刪除 API），見附錄 B.2。

### 1.11 前端：後台版面、守衛、會員／訂單／商品頁（spec §7；Task 4、9、13、18）

- **版面與守衛（Task 4）**：紅燈 [task-4-red.txt](evidence/phase-6a/task-4-red.txt)（總覽 `8bc04e6`，14 failed、2 passed）、[task-4-red-fix1.txt](evidence/phase-6a/task-4-red-fix1.txt)（`42a6f4d`，4 failed、31 passed）、[task-4-red-fix2.txt](evidence/phase-6a/task-4-red-fix2.txt)（`df820fd`，2 failed）；修正 frontend `72d1f09`（`AdminLayout.vue`、`utils/adminMenu.js`、`router/index.js` 的 `meta.permission`、`userStore` 記錄 `permissions`、Header 的工作人員入口）、`2bae6a9`（過期 token 一律導 `/admin/login`、`/admin/manage` 父層轉址 dashboard、登入後先取權限、隱藏工作人員的手機入口與前台後台連結）、`94bde2d`（手機版 `data-testid` 與一般會員對照）。審查指出的 `test_admin_access.py` 守衛非同步假綠（admin 開 website／service，goto 後 URL 已是目標）在 fix round 1 以錨點與權限分支測試補強。
- **會員頁（Task 9）**：[task-9-red.txt](evidence/phase-6a/task-9-red.txt)（`f842cc9`，6 failed、34 passed）→ frontend `cd4bbf7`（列表搜尋、角色篩選、分頁、詳情、換角色）；fix round 1（總覽 `90a5a11`、frontend `96bd0cd`）：詳情 400／404 只顯示行內訊息、其他錯誤顯示載入失敗，`tradeRequest` 新增 `silentStatuses`；fix round 2（總覽 `a96d81d`）：詳情 404 輪拆成各自全新載入並等回應；突變 M5–M7 皆殺（ledger）。
- **訂單頁與會員取消（Task 13）**：見 §1.6；fix round 1 `34fb7c1`、`de6eb93`（`userprofilePage.vue` 既有的 eslint error 清理）；列表失敗不改篩選狀態、防連點、狀態文字共用、「已逾時」篩選選項文字改為「已逾時（已結轉）」並加 title 提示（spec §13 第 12 點）。現行 `npx --no-install eslint src/utils/api.js src/views/admin/userprofilePage.vue` 無輸出（0 error；spec §8 第 7 點 `api.js` 兩個既有 error 在 P6a 期間已清除，Task 0 (i) 確認原為 `:218`、`:657`）。
- **商品頁與主線 E2E（Task 18）**：[task-18-red.txt](evidence/phase-6a/task-18-red.txt)（`d956224`，9 failed）→ frontend `d1251eb`（列表篩選與勾選批次上下架與刪除、新增、編輯含圖片上傳；主線 E2E：商品管理員新增並上架 → 前台搜尋看得到 → 會員購買付款 → 客服後台找到訂單並退款 → 會員「我的訂單」顯示「已退款」）；fix round 1 [task-18-fix1-red.txt](evidence/phase-6a/task-18-fix1-red.txt)（`41fbe47`，5 failed、16 passed）→ `0314e52`：審查發現 seed 中有 7 筆 food／hotel 行程同時有 `tour_detail`，GET 詳情回 travel 區塊，編輯頁依 `hasDetail` 兩個子物件都送 → PATCH 400「小分類與填寫的內容不符」而無法儲存（讀碼推定後在紅燈重現），改為依小分類決定送哪個子物件；fix round 2 [task-18-fix2-red.txt](evidence/phase-6a/task-18-fix2-red.txt)（`3479ce4`，1 failed、6 passed）→ `93fe693`：新增表單切換小分類時清除房型檔案，不上傳舊房型檔。突變 [task-18-mutation.txt](evidence/phase-6a/task-18-mutation.txt)。使用者 2026-12-01 裁決：頁尾「常見問題」先隱藏，公開 FAQ 與 `serviceSetting.vue` 的雙層 Header 交 P6b。

### 1.12 spec §8 收進 P6a 的項目：處理結果

| spec §8 | 結果 |
|---|---|
| 1 會員手動取消訂單（B.0） | §1.6；前端 `8a7e14e`；`/admin/personalOrder` 空頁（P5 附錄 B.0）：`router/index.js:127-131` 改為 redirect 到會員中心訂單分頁（spec §7.3，frontend `8a7e14e`；`e2e/test_member_center.py:280` 開該網址驗證） |
| 2 「無折扣」統一 NULL | §1.4 |
| 3 解除綁定刪掉保留中的券 | §1.3；`docs/lock-order.md` §13，P5 時記錄的已知限制已移除 |
| 4 會員訂單列表總數與資料不同快照、`first_item` 可能 NULL | §1.5（後台列表的 `first_item` NULL 由 `test_admin_orders_first_item_null_ok` 涵蓋） |
| 5 取消路徑的點數釋放沒有測試 | §1.6（`test_cancel_releases_reserved_points`、`test_cancel_releases_reserved_coupon`） |
| 6 會員中心側欄 `router.replace` 改 `push`，補 E2E | §1.6；E2E 在 `e2e/test_member_center.py`（Task 13 紅燈 `4f6e77b`） |
| 7 `api.js:218`、`:657` 兩個 eslint 錯誤 | §1.11：現行 0 error |
| 8 `docs/db-contract.md` 碰到的段落更新過期行號 | Task 1、5、8、10 隨改動更新；Task 20 逐條核對並更新的範圍（改以 backend `1dfe631` 的行號，總覽 `bc11396` 與其後的補修 commit）見附錄 B.4。**契約其餘段落的 `file:line` 是 P1 起草、經 P2–P5 局部更新的值，P6a 沒有重核** |

### 1.13 必須修改的既有測試（GC17；以 `git diff -U0 refs/tags/phase-5..HEAD -- tests e2e` 中 phase-5 時已存在的檔案為準）

規則：每一條必須修改的既有測試逐條列出（檔名:行號〔phase-5〕、原斷言、新斷言、理由）；純新增的測試與 helper 不在此列。

| 檔案:行號（phase-5） | 原斷言 | 新斷言 | 理由 |
|---|---|---|---|
| `tests/test_product_routes.py:61-62`、`:71`、`:74`（`test_admin_patch_tour_is_reachable`） | body `{"tour_product": {}, "travel": {"features": "not-an-array"}}`，訊息 `欄位未填寫正確` | body `{"product_name": 123}`，訊息 `「商品名稱」必須是文字` | Task 15 把 PATCH 改用 POST 的欄位名，舊 body 在新 validator 回的是別的 400；仍是「走到 PATCH 路由、被 validator 擋下、不改資料」的目的 |
| `tests/test_product_routes.py:79-80`，並在 `:86` 之後新增一條斷言（HEAD 為 `:88`）（`test_delete_tour_releases_db_connection`） | 沒有子表的行程回 200（行程其實沒被刪） | 另斷言 `SELECT count(*) FROM tour WHERE tour_id = …` 為 0 | spec §6.3：沒有子表的行程原本回 200 卻沒被刪；加 `db` fixture |
| `tests/test_api_smoke.py:437-438`（`test_admin_product_empty_result`） | `"data" not in r.json()`（`resStatus` 在空結果時不輸出 `data`） | `r.json()["data"] == {"data": [], "total": 0}` | 商品後台列表補 `total`，空頁也帶 `data: []` 與實際 `total`（共用約定「列表回應」） |
| `tests/test_trade_checkout.py:432`、`:591`、`:818` | `_order_discount(db, order_id) == ("none", None)` | `== (None, None)` | V8：無折扣在 DB 一律為 NULL（寫入點 `controllers/discounts.js:128`、`utils/trade.js:344`）；API 輸出的 `money.discount_type` 仍是 `'none'` |
| `tests/test_seed.py:18`（`SEED_COUNTS`） | `"user": 3`、`"user_level": 3` | `6`、`6` | Task 8 seed 新增三個工作人員帳號（各一列 `user_level`） |
| `tests/test_seed.py:275-294`（`ORDERS`，13 列） | `discount_type` 欄為 `"none"` | `None` | V8 與 seed 來源 `extra_seed.sql` 的 13 筆 `'none'` 轉 NULL |
| `tests/test_seed.py:79-83`（`test_seed_roles_match_authorize_roles`） | 只比對 `SEED_USERS` | 比對 `SEED_USERS \| SEED_STAFF` | 工作人員帳號 |
| `tests/test_seed.py:173-177`（`test_seed_natural_keys_are_not_duplicated`）、`:537`（`test_seed_points_follow_rules`） | email 清單、各會員點數 | 清單加入工作人員；工作人員 0 點 | 同上 |
| `tests/test_migrations.py:1`、`:16`、`:21` | `test_flyway_applied_v1_to_v6`，版本 ≥ {1..6} | `test_flyway_applied_v1_to_v8`，版本 ≥ {1..8} | V7、V8 |
| `tests/test_validator_sweep.py:70`、`:133`（SWEEP_JS 與 `test_middlewares_read_joi_errors_only_through_user_message` 的 parametrize） | 既有 target 與 handler 清單 | 加入 admin、adminOrders、商品列表／編輯／刪除等新 validator；掃描時略過純數字的路徑片段 | GC11：新增或修改的 middleware 一律經 `userMessage()`，並納入掃描（既有 target 的斷言沒有改） |
| `tests/test_validator_sweep.py:30`（phase-5；HEAD 為 `:31`）（`queryVals`，總覽 `1c527e7` 修改） | 原值：`const queryVals = ['', '1e30', '-1e30', 'x', '1.5', '0', '-1', '9007199254740993', '5', ['1', '2'], { a: '1' }, ' ', 'Infinity', '1e-30', '0x10', '1e400']` | 新值：同一陣列在 `'1e400'` 後加 `'\u0000'`、`'a\u0000b'`、`'\u007f'`（共 19 項） | final fix round：sweep 的 query 輸入要涵蓋控制字元（對應 `NO_CONTROL_CHARS`）；只加輸入，既有斷言沒有改 |
| `tests/test_trade_payment.py:565-579` | 檔內私有的 `_wait_until_blocked_by` | 改用 `tests/conftest.py::wait_until_blocked_by` | Task 6 fix round 1 去重（重構，commit `98af6a5`）；斷言不變 |
| `e2e/test_member_flow.py:341`、`:360` | 註解稱 resetpw／forgotpw 不會預取 `login/status` | 註解改為兩條路由都會預取 | Task 4 之後任何路由有 token 都會預取 status；只改註解（`df820fd`） |

final fix round 2 沒有再修改任何既有測試：`tests/test_admin_keyword_control_chars.py` 是 final fix round 新增的檔案，round 2 只在其後追加新測試。

另外：計畫列的 `tests/test_product_routes.py:41`（`test_admin_detail_still_requires_admin`）經開工前掃描（R14）裁決不改；`tests/db_contract.py` 沒有被修改（`git diff refs/tags/phase-5..HEAD -- tests/db_contract.py` 為空：它只記 view／function，沒有 migration 版本或 seed 筆數）；`tests/test_build_seed.py` 是純新增（Task 8 的工作人員與 NULL 斷言，另有 `_table_rows` regex 在 `1c15116` 修正，屬新增 helper 的修正）；`tests/test_permission_matrix.py` 是 P6a 新檔，Task 5、11、12、15、17 依漂移規則更新 `members.list`、`orders.list`、`orders.cancel`、`product.patch`、`product.images` 的列（見該檔各列行尾註解）。

### 1.14 與 spec 的差異（計畫階段發現 P1–P8、各 Task 的使用者裁決、計畫偏離）

格式：**決定 — 理由 — 處理結果**；ledger 沒有寫理由的寫「未記」，不補寫。

**計畫階段發現（計畫「Ruling」區塊，spec §13 第 1–9 點）**

| # | 決定 | 理由 | 處理結果 |
|---|---|---|---|
| P1 | 換角色改為「鎖內確認操作者仍是 admin」＋「不能改自己」，刪除 409 分支與其測試；不開 seed 唯讀例外 | seed 的 bob 是唯讀 admin，「只剩一位」在測試環境排不出來；原流程讓已被降級的人在併發時仍完成寫入 | Task 6；spec §13 第 1 點；之後再改鎖法（第 10 點，§1.2） |
| P2 | 無折扣 NULL 拆成 V8，seed 來源一併改 | Flyway 先跑 versioned 再跑 `R__seed`，V7 碰不到乾淨 volume 的 seed；已套用的 versioned migration 不能改 | Task 8、10；spec §13 第 2 點 |
| P3 | PATCH 的欄位統一範圍是整個 body | spec §6.2 第 1 點範圍不明；前端新增與編輯共用同一組欄位 | Task 15；spec §13 第 3 點 |
| P4 | 既有房型名稱不可改（400） | `cart_item.room_type`、`order_item.room_type` 以文字對應 `hotel_room.title` 計算空房，改名會讓空房失準而超賣 | Task 15；spec §13 第 4 點 |
| P5 | 收藏 INSERT 撞 23503 → 404，訊息沿用「查無此旅遊項目」 | 同一端點對「行程不存在」不應回兩種文字；購物車同（R2） | Task 16；spec §13 第 5 點 |
| P6 | 會員訂單列表的 tie-break 已存在，只修 `COUNT` 與付款紀錄排序 | `controllers/orders.js:57` 已有 `o.order_id`（phase-5） | Task 11；spec §13 第 7 點 |
| P7 | 解除綁定只鎖一列 | `user_coupon` 有 `UNIQUE (user_id, coupon_id)`（V1 `:420`），起草時誤判為沒有 | Task 7；spec §13 第 6 點 |
| P8 | 不新增索引 | 後台訂單列表的篩選都在 `orders` 上，展示等級的資料量 | spec §13 第 9 點 |
| 不確定點 1（第 8 點） | 矩陣不把 500 當預期值；找不到非 500 探測的端點 `passed = None`、`p6b = True`，只斷言不是 401／403 | 避免 P6b 尚未修好的端點讓 P6a 的矩陣變紅 | Task 0 把 `changeinfo.post／.delete` 改探測 `{"tour_ids": []}` 後，27 支皆有 400／404／200 的探測值；**現行 `ENDPOINTS` 沒有 `p6b=True` 的列（0 格）** |

**各 Task 的使用者裁決與主對話裁決（時間為 ledger 記載）**

| Task | 裁決 | 理由與代價 |
|---|---|---|
| 2 | 複審由只派 opus 改為雙審（使用者 2026-11-30）；`Endpoint` 加 `files` 欄位並把探測改為真正的 multipart；`requirePermission([])` 傳入空陣列時不 throw（已知缺口，不改程式） | 原前提「`data=` 送出的是 multipart」錯誤（實為 urlencoded）；空陣列 perms 為 `[[]]`，執行時必 403，屬既有行為 |
| 4 | 頁尾「常見問題」先隱藏、公開 FAQ 與 `serviceSetting.vue` 雙層 Header 交 P6b；過期 token 統一導 `/admin/login`；審查建議全收（2026-12-01） | 頁尾連結指向 `/admin/manage/service`，被 `meta.roles: ['admin']` 擋住（spec 的設計造成）；代價：FAQ 暫時沒有入口 |
| 5 | 做 fix round 1（測試鑑別力、契約）；`role=''` 後端不動（回 400，全部角色要省略參數）、未知 query 參數 400（2026-12-01） | 前端 Task 9 自帶 `limit`、不送空參數 |
| 6 | 換角色鎖法根治（一趟 `ORDER BY user_id` 鎖 admin∪目標、`FOR NO KEY UPDATE`、鎖後檢查操作者仍是 admin）；`user_ids` 驗證層正規化；`user_id 不存在` 訊息改「使用者不存在」；`wait_until_blocked_by` 去重（2026-12-01） | 審查發現三方交錯與多列 FK INSERT 兩種死鎖；spec §13 第 10 點 |
| 7 | 有必修就退回；建議項一併修；反向競爭（404）不補測試 | §13 盤點錯漏（`trade.js:416` 屬 `refundOrder`、漏 `trade.js:329`、漏 `coupon.js:168` 的 RI 隱含 KEY SHARE） |
| 8 | 使用者執行 `down -v`（2026-12-01）；不做工作人員實際密碼登入測試 | 登入會 UPDATE seed 列，違反 GC9 seed 唯讀 |
| 10 | 改寫 5 個 commit 的 `Co-Authored-By` 為 Sonnet 5.5（2026-12-02） | 主對話派工 prompt 寫錯署名；內容不動（tree hash 不變） |
| 11 | 五項建議現在修；已退款券訂單 `discount.coupon` 為 null 記為發現並補測試鎖定現況；空字串篩選參數依 Task 5 先例後端不動 | spec §13 第 11 點；前端 Task 13 省略空參數 |
| 12 | 修 §14 無環推理、`no_deadlock` 斷言、補超時後取消邊界測試；兩支 `post_cancelOrder` 重複不動 | 取消可能單向等待 `trade.js:303`、`admin.js:304` 的持有者，無環理由改寫 |
| 13 | 建議全修；「已逾時」篩選現在改選項文字＋spec §13 已知限制，P6b 後端改衍生狀態；`userprofilePage.vue` eslint 另開 commit（2026-12-02） | spec §13 第 12 點 |
| 14 | 上下架鎖法改回原計畫 `FOR UPDATE`（保留鎖後列數檢查與 `limit≤50`、`keyword≤100`）；改寫 9 個 commit 訊息（內容不動）；保留 `FOR UPDATE`，結帳建單前依 `tour_id` 預鎖 `FOR KEY SHARE`（2026-12-02）；之後 fix round 5 把預鎖移到取消舊單之後 | 見 §1.8；spec §13 第 13、14 點 |
| 15 | travel 天數 ≥ 1、其餘可 0；同飯店房型名稱重複回 400；價格整數與字串長度上限、整數上限（INTEGER／SMALLINT）、`preference` 下限、房型名稱上限 100；營業時間接受現有 seed 格式（主對話裁決方案 1，不動 seed）（2026-12-02） | 現有 `business_hours` 含逗號多段與 `00:00`；spec §13 第 15 點 |
| 17 | 儲存 key 加序號 `products/images/<ISO>-<i>-<原檔名>`（更新共用約定），其餘審查建議現在修（2026-12-03） | 同一請求內同名檔同毫秒會互相覆蓋 |
| 18 | 推翻計畫「上傳檔留在 volume」，改為測試精準清理自己上傳的檔；新增 `utils/adminProduct.js` 與 4 支計畫外的測試接受（ledger：超出範圍、接受）；房型圖片上傳 UI 是新功能，Task 18 報告列為待裁決，之後的 fix round 依此繼續補測試 | 理由：未記；Task 19 的證據顯示 `uploads/products` 沒有 `p3*` 殘留 |
| 19 前置 | 延後事項三分：測試檔修改先做一輪（`5c28383`、`59f18ad`）、文件措辭留 Task 20、後端行為變更列為 P6a 後續事項（advisor 建議） | 見附錄 B.3 |

**計畫偏離（全部列出）**

- `utils/resStatus.js` 的 409 回應可帶 `dbdata`（Task 16；刪除被擋時回 `data.blocked`；共用函式、向後相容）。
- Task 14 的鎖模式先改 `FOR NO KEY UPDATE`（主對話裁決，避免與子表 FK 檢查互卡）後被使用者撤回改為 `FOR UPDATE`（spec §13 第 13 點）。
- Task 14 BLOCKED（刪除路徑現況無交易無鎖，原計畫的原子性突變殺不到）→ 主對話裁決：§15 照實寫、採鎖後列數檢查＋holder 刪除測試。
- Task 15 BLOCKED（現有營業時間格式含逗號多段與 `00:00`）→ 裁決接受現有格式，不動 seed。
- `members.roles` 的必填訊息、`user_id 不存在` 訊息改以「使用者」表達（GC11，Task 1、6）。
- 結帳預鎖（Task 14 fix round 4／5）、編輯商品的錯誤路徑 ROLLBACK（Task 15 fix round 1）、房型名稱上限 100（Task 15 fix round 2）、圖片檔名清理與回收（Task 17）都是審查發現後新增的工作，不在原計畫內。
- Task 18 新增 `utils/adminProduct.js`（前端商品資料轉換）、房型圖片上傳 UI（新功能，使用者接受）。

### 1.15 各 Task 的 fix round 數與審查（ledger）

Task 0（amend 1 次）、1（1）、2（2）、3（0，單審）、4（2）、5（1）、6（1＋2＋2b）、7（1）、8（1）、9（2）、10（1）、11（1＋1b）、12（1＋1b）、13（2）、14（8）、15（2＋2b＋2c）、16（1＋1b）、17（2）、18（2）、19 前置（2）。雙審的 Task 都是 reviewer-opus 與 reviewer-fable 平行、互不看對方結果，由主對話比對；複審多半只派 opus（使用者同意）。重複出現的同類錯誤：lock-order 的全稱句與例外矛盾（Task 14 第二次出現後，依 advisor 建議改為「清單化＋清單外不得有全稱句」，fix round 8 通過）。

## 2. 權限矩陣結果表

來源：`docs/reports/evidence/phase-6a/matrix-final.xml`（`uv run pytest tests/test_permission_matrix.py --junitxml=…`，final fix 之後的 Task 19 產生；227 passed，6.58s；final fix 之前的第一次 `matrix.xml` 為 227 passed、6.82s，兩份的 155 格狀態碼與 31 個「無 token」案例逐格比對完全一致，表不變；`test_matrix` 155 格＝31 端點 × 5 角色，每格的 `status` property 是實際回應的狀態碼）。格內為該角色打該端點「探測請求」的實際狀態碼：**403＝被權限守衛擋下（且 DB 指紋不變）**；其餘＝通過守衛後 validator／controller 的結果（400 驗證、404 查無資料、200 唯讀），該格同時斷言不是 401／403 且等於 `ENDPOINTS` 的 `passed`。「無 token」欄：`test_matrix_requires_token[<端點>]` 31 個案例全數通過（斷言 `status_code == 401`；xml 沒有為這些案例記錄狀態碼，所以格內寫 `401` 的意思是「斷言 401 且通過」，不是另外量到的值）。`p6b=True` 的端點：**0 支**（見 §1.14 不確定點 1）；僅 `product.detail`（隨機 uuid 仍回 200 查詢成功）與 `coupons.get`（探測請求被 validator 以 400 擋下，訊息帶 ASCII 引號與參數名）屬「只能代表守衛」的弱斷言格，分別留 P6b 的行為修正時照漂移規則更新。

產生這張表的指令（不 commit 的一段 `uv run python -I -`，在專案根目錄執行，從 stdin 讀程式；本報告的表就是它的輸出）：

```
uv run python -I - <<'PY'
import xml.etree.ElementTree as ET
root = ET.parse("docs/reports/evidence/phase-6a/matrix-final.xml").getroot()
roles = ["admin", "product_manager", "marketing", "support", "User"]
order, cell, tok = [], {}, {}
for tc in root.iter("testcase"):
    name = tc.get("name")
    param = name[name.index("[") + 1:-1] if "[" in name else ""
    failed = tc.find("failure") is not None or tc.find("error") is not None
    if name.startswith("test_matrix_requires_token["):
        order.append(param)
        tok[param] = "failed" if failed else "401"
    elif name.startswith("test_matrix["):
        role, ep = param.split("-", 1)
        status = [p.get("value") for p in tc.iter("property") if p.get("name") == "status"][0]
        cell[(ep, role)] = status + ("" if not failed else "!")
print("| 端點 | " + " | ".join(roles) + " | 無 token |")
print("|---|" + "---|" * (len(roles) + 1))
for ep in order:
    print(f"| `{ep}` | " + " | ".join(cell[(ep, r)] for r in roles) + f" | {tok[ep]} |")
PY
```

| 端點 | admin | product_manager | marketing | support | User | 無 token |
|---|---|---|---|---|---|---|
| `members.list` | 200 | 403 | 200 | 200 | 403 | 401 |
| `members.detail` | 404 | 403 | 404 | 404 | 403 | 401 |
| `members.search` | 404 | 403 | 404 | 404 | 403 | 401 |
| `members.roles` | 400 | 403 | 403 | 403 | 403 | 401 |
| `members.coupons` | 404 | 403 | 404 | 404 | 403 | 401 |
| `members.unbind` | 400 | 403 | 400 | 403 | 403 | 401 |
| `changeinfo.post` | 400 | 400 | 403 | 403 | 403 | 401 |
| `changeinfo.get` | 200 | 200 | 403 | 200 | 403 | 401 |
| `changeinfo.patch` | 400 | 400 | 403 | 403 | 403 | 401 |
| `changeinfo.delete` | 400 | 400 | 403 | 403 | 403 | 401 |
| `orders.refund` | 404 | 403 | 403 | 404 | 403 | 401 |
| `orders.list` | 200 | 403 | 403 | 200 | 403 | 401 |
| `orders.detail` | 404 | 403 | 403 | 404 | 403 | 401 |
| `orders.cancel` | 404 | 403 | 403 | 404 | 403 | 401 |
| `product.add` | 400 | 400 | 403 | 403 | 403 | 401 |
| `product.images` | 400 | 400 | 403 | 403 | 403 | 401 |
| `product.list` | 200 | 200 | 403 | 200 | 403 | 401 |
| `product.detail` | 200 | 200 | 403 | 200 | 403 | 401 |
| `product.status` | 400 | 400 | 403 | 403 | 403 | 401 |
| `product.patch` | 400 | 400 | 403 | 403 | 403 | 401 |
| `product.delete` | 400 | 400 | 403 | 403 | 403 | 401 |
| `promotions.get` | 200 | 403 | 200 | 200 | 403 | 401 |
| `promotions.upsert` | 400 | 403 | 400 | 403 | 403 | 401 |
| `promotions.delete` | 400 | 403 | 400 | 403 | 403 | 401 |
| `coupons.get` | 400 | 403 | 400 | 400 | 403 | 401 |
| `coupons.detail` | 404 | 403 | 404 | 404 | 403 | 401 |
| `coupons.post` | 400 | 403 | 400 | 403 | 403 | 401 |
| `coupons.update` | 400 | 403 | 400 | 403 | 403 | 401 |
| `coupons.expiry` | 400 | 403 | 400 | 403 | 403 | 401 |
| `coupons.delete` | 400 | 403 | 400 | 403 | 403 | 401 |
| `coupons.assign` | 400 | 403 | 400 | 403 | 403 | 401 |

## 3. 測試方法

### 3.1 測試分層（總 spec §4.2 四層）

下表的數量是各檔的收集數（`uv run pytest --collect-only -q <檔>`，截至總覽 `59f18ad`）；檔內有些測試跨層，以主要目的歸類。P6a 新增的檔案標 ★。

| 層 | 檔案（收集數） | 重點 |
|---|---|---|
| 單元／權限表 | ★`tests/test_permissions.py`（22）、`tests/permission_table.py`（手抄的預期表，非測試檔） | 預期表與後端 `utils/permissions.js` 比對、`user_role_check` 約束、五種角色可指派；測試端另寫一份預期表而不 import 後端的表（spec §2.3），改錯表時測試不會跟著錯 |
| API 契約 | ★`tests/test_permission_matrix.py`（227）、★`tests/test_admin_members.py`（27）、★`tests/test_admin_orders.py`（27）、★`tests/test_admin_products.py`（195）、★`tests/test_product_delete.py`（21）、★`tests/test_order_cancel.py`（32）、`tests/test_member_orders.py`、`tests/test_trade_checkout.py`、`tests/test_google_login.py` 等既有檔新增的案例 | 權限矩陣（§2）、會員列表與換角色、後台訂單列表與詳情、商品 §6.1 十二點與編輯規則、刪除與圖片上傳（`test_admin_products.py` 含 §1.10 的上傳案例）、取消規則 |
| 安全／越權 | `tests/test_permission_matrix.py`（`test_denied_valid_request_changes_nothing`：被擋時 DB 指紋 `db_fingerprint` 前後相同；`test_upload_guard_runs_before_multer`：未授權角色帶檔案打上傳端點回 403 且儲存區沒有新檔；`test_staff_roles_rejected_by_member_apis`；`test_demoted_support_old_token_refund_is_403`：降級後舊 token 立即失效） | 權限只認後端（GC10 的反目標：不只靠前端守衛） |
| DB 狀態 | `tests/test_migrations.py`（`test_flyway_applied_v1_to_v8`）、`tests/test_seed.py`、`tests/test_build_seed.py`、`tests/test_db_contract.py` | V7、V8、seed 工作人員與無折扣 NULL |
| 併發與鎖 | ★`tests/test_checkout_tour_lock.py`（6）、`tests/test_admin_members.py`、`tests/test_order_cancel.py`、`tests/test_product_delete.py`、`tests/test_admin_products.py` 內的 holder 與 Barrier 測試；清單與逐項說明見 `docs/lock-order.md`「對應的測試」 | 決定性的鎖等待（holder 連線持鎖、`wait_until_blocked_by` 輪詢 `pg_stat_activity` 確認請求卡在鎖上、以 `pg_stat_activity.query` 斷言卡在預期的語句）；只需「不 500、結果一致」者用 `threading.Barrier` 多輪 |
| E2E | ★`e2e/test_admin_access.py`（36）、★`e2e/test_admin_members.py`（8）、★`e2e/test_admin_orders.py`（16）、★`e2e/test_admin_products.py`（23，含主線 E2E）、`e2e/test_member_center.py`（取消、側欄上一頁、`personalOrder` 轉址）、`e2e/test_member_flow.py`；`e2e/` 合計 204 | 守衛與選單（一般會員被導回首頁、商品管理員看不到訂單選單、換角色後選單立即改變）；後台商品／訂單／會員頁；P6a 主線（商品管理員上架 → 前台看得到 → 會員購買 → 客服退款 → 會員看到已退款） |

### 3.2 值得一看的技巧

1. **權限矩陣的參數化與 junit 表**（§2）：每格以 `record_property("status", …)` 記下實際狀態碼，報告的表直接由 `matrix-final.xml` 產生（第一次的 `matrix.xml` 結果相同），不手抄；`test_matrix_covers_every_admin_route` 以 Node 讀四個 router 的 `.stack`，路由有新增而 `ENDPOINTS` 沒有列就紅。
2. **被擋不只要 403，還要「DB 沒變化」**：`db_fingerprint` 對九張表各取 md5，被擋的請求前後必須相同。
3. **決定性的併發測試**（Task 6、7、12、14、16）：由測試自己的連線扮演競爭的一方並持鎖，API 只送另一方，輪詢 `pg_stat_activity` 確認它卡在鎖上，才放行並斷言回應；「物理順序前提」（`reversed_physical_order`：先確認 X 的 ctid 排在 Y 之前，否則整批重建）讓「拿掉 `ORDER BY` 必紅」成立，且重建失敗時測試自己失敗而不是假綠。
4. **用變異版驗證測試的鑑別力**：每個 Task 的 `*-mutation.txt`（拿掉 `FOR UPDATE`、`ORDER BY`、`BEGIN`／`COMMIT`、某個條件）都要有對應測試轉紅；存活的突變（例如 Task 14 的 M22、Task 7 的 M3）在補測試後被殺，或在報告註明為等價突變／防禦性程式（不是靠說明蒙混）。
5. **以 `page.expect_response` 等 API**（GC20）：後台頁的錨點不能在 API 回應前就成立；Task 9 的 404 輪因此拆成各自全新載入並等回應。
6. **seed 帳號唯讀**（GC9）：本階段新增的三個工作人員帳號同樣唯讀，需要寫入的測試一律 `make_user(role=…)`。
7. **證據可重現**：上傳目錄的清單檢查只擋 `find` 的錯誤、證據檔去除絕對路徑、`reversed_physical_order` 等 helper 集中在 `tests/conftest.py`。

### 3.3 測試數量與 CI 結果

| 次數 | passed | xfailed | skipped | pytest 耗時 | 牆鐘 | exit code |
|---|---|---|---|---|---|---|
| **final fix 之後** 乾淨環境第 1 次（`down -v` 後；[task-19-clean-ci-final.txt](evidence/phase-6a/task-19-clean-ci-final.txt)；總覽 `64a0685`、backend `fcf2ef5`、frontend `250b65e`）；summary：`1667 passed in 355.54s (0:05:55)` | **1667**（1463＋204） | 0 | 0 | 355.54s | 400s | 0 |
| **final fix 之後** 第 2 次（保留 volume）；summary：`1667 passed in 378.62s (0:06:18)` | **1667** | 0 | 0 | 378.62s | 386s | 0 |
| 歷史：final fix 之前的第 1 次（`down -v` 後；[task-19-clean-ci.txt](evidence/phase-6a/task-19-clean-ci.txt)；總覽 `59f18ad`、backend `1dfe631`、frontend `93fe693`） | 1631（1427＋204） | 0 | 0 | 362.07s | 同 pytest（外層腳本記 362s） | 0 |
| 歷史：final fix 之前的第 2 次（保留 volume） | 1631 | 0 | 0 | 357.74s | 365s | 0 |
| 歷史：前置預跑（現有 volume，`5c28383` 前後，ledger） | 1631 | 0 | 0 | 359s（ledger） | — | 0 |
| GitHub Actions `phase-6a` 分支 run 47247865601；summary：`1667 passed in 304.92s` | **1667** | 0 | 0 | 304.92s | — | success |
| GitHub Actions `main` run 47248940657（合併後）；summary：`1667 passed in 256.40s` | **1667** | 0 | 0 | 256.40s | — | success |
| GitHub Actions tag `phase-6a` run 47248988934；summary：`1667 passed in 251.94s` | **1667** | 0 | 0 | 251.94s | — | success |

「耗時」的量法：final fix 之後兩次的「pytest 耗時」抄 pytest summary 行，「牆鐘」是外層腳本量到的時間（400s、386s），兩者不同。final 證據檔記錄：`down -v` 後 volume 與 `compose ps -a` 為空、volume 重建時間 2026-12-03T11:14:39Z、flyway 紀錄 `Empty Schema` → V1…V8 → `Successfully applied 10 migrations … now at version v8`，第 2 次為 `Schema "public" is up to date`（volume 時間不變）；兩次結束後 DB 無 `p3-` 行程與測試前綴使用者殘留、`uploads/products` 無 `p3*`。`userProfile` 頭像檔第 1 次後 5 個、第 2 次後 10 個（既有頭像測試不清理，見 B.2 #16）。final fix 之前第 1 次的 362s 與 pytest 摘要的 362.07s 是同一個數字，第 2 次的 365s 是外層牆鐘、pytest 報 357.74s（`task-19-clean-ci.txt` 的 Task 20 補註）。`matrix.xml`、`matrix-final.xml` 的 `hostname` 是產生這兩份 junit 的主機名稱，照實保留。

**final fix 之前的 Task 19（1631）保留為歷史；最終結果為 final fix 之後重跑的兩次連跑 1667 passed。** final fix round 的本機執行：`tests` 1445 passed（`1c527e7` 前 1427，新增 `tests/test_admin_keyword_control_chars.py` 18 筆）。round 2 的本機執行（backend `fcf2ef5`）：`tests` 1463 passed（新增 18 筆：country／region 8 筆紅燈轉綠、keyword 首尾空白 trim 9 筆回歸、country／region 正常值回 200 一筆〔總覽 `fb17c15`〕）、`e2e` 204 passed。

測試數量變化：**959 → 1667**，淨增 708（`tests/` 844 → 1463、`e2e/` 115 → 204）。final fix 之前（Task 19 當時）為 959 → 1631，淨增 672（`tests/` 844 → 1427 ＝ 新檔 557＋既有檔新增 26；`e2e/` 115 → 204 ＝ 新檔 83＋既有檔新增 6）；final fix 兩輪再增 36 筆（`tests/` 1427 → 1463）。各 Task 結束時 ledger 記錄的 passed 數（僅供參考）：Task 2 fix round 1：1053、fix round 2：1055、Task 8：1103、Task 11：1153、Task 14：1231、Task 15：1354、Task 17：1427（`tests/`）、Task 18：e2e 204。

## 4. 操作指南

### 4.1 切到這個版本並啟動

```bash
git clone https://github.com/nohungry/tripeasy.git && cd tripeasy
git clone -b "$(grep BACKEND_REF refs.env | cut -d= -f2)" https://github.com/nohungry/tripeasy-backend.git backend
git clone -b "$(grep FRONTEND_REF refs.env | cut -d= -f2)" https://github.com/nohungry/tripeasy-frontend.git frontend
scripts/ci.sh        # 啟動全部服務並跑測試
```

目前（合併前）`refs.env` 是 `BACKEND_REF=phase-6a`、`FRONTEND_REF=phase-6a`；合併、打 tag 之後的指向由主對話決定（同 `phase-4.md` §4.1 的說明）。日後推送時 `phase-6a` 同時是分支名與 tag 名，要寫 `refs/heads/phase-6a`（GC2、spec §10）；總覽先於子 repo 推 `phase-6a` 會讓 CI checkout 失敗，推送時先推 backend／frontend（Task 0 觀察）。**從舊 volume 升級要小心**：V7 的 `DO $$` 預檢會在 `user.role` 有清單外的值時中止並列出；seed 新增三個工作人員帳號與 13 筆無折扣 NULL，只在乾淨 volume 的 `R__seed` 一次套用，既有 volume 要 `docker compose down -v` 後重建（由使用者執行，GC7）。

### 4.2 測試帳號與 seed 的使用

seed 帳號（密碼 `Tripeasy123`）：會員 `alice@example.com`（`User`）、`carol@example.com`（`User`）、管理員 `bob@example.com`（`admin`）；**P6a 新增的三個工作人員**：`pm@example.com`（`product_manager`，`商品管理員`）、`marketing@example.com`（`marketing`，`行銷人員`）、`support@example.com`（`support`，`客服人員`），各一列 `user_level`（`Level 1`、`初心旅人`、`travel_point = 0`）。**seed 帳號唯讀**（GC9）：不要用它們做換角色、解除綁定、取消、退款、商品編輯、收藏、購物車、建單、付款；登入也會寫 `login_attempts`（值不變）、Email 登入會 UPDATE `user` 列，所以測試只用 JWT 驗證 `login/status`（`test_seed_staff_can_get_login_status`）。需要寫入一律 `make_user(role=…)`。

### 4.3 手動操作路徑（後台）

> **未實測**：本節是依 e2e 測試與程式碼整理的操作說明，**這次沒有手動實跑**（spec §10：P6a 不個別手動走查，等 P6a、P6b 全部結束後一次手動跑完整一輪）。每個步驟列出覆蓋它的 e2e 測試，供審閱時對照。

1. **登入與入口**：工作人員從 `#/admin/login` 登入（或首頁登入後，Header 有「後台」入口；工作人員看不到「會員中心」與「購物車」入口，因為這些 API 對工作人員一律 403）。登入後前端以 `login/status` 為準取得 `role` 與 `permissions`，不信任 localStorage。覆蓋：`e2e/test_admin_access.py`。
2. **各角色看得到的選單**（後台版面左側；依 `utils/adminMenu.js` 與 spec §2.2 的權限表）：
   | 角色 | 儀表板 | 商品管理（`product:read`） | 訂單管理（`order:read`） | 會員管理（`member:read`） |
   |---|---|---|---|---|
   | `admin`（超級管理員） | ✓ | ✓ | ✓ | ✓ |
   | `product_manager`（商品管理員） | ✓ | ✓ | — | — |
   | `marketing`（行銷） | ✓ | — | — | ✓ |
   | `support`（客服） | ✓ | ✓（唯讀） | ✓ | ✓（唯讀，不能換角色） |
   `website`、`service` 兩個既有頁面只有 `admin` 進得去且不在選單（留給 P6b）。沒有權限的路由被導回後台首頁，一般會員被導回網站首頁，訪客導登入頁。覆蓋：`e2e/test_admin_access.py`。
3. **商品**：列表（篩選、勾選批次上架／下架、刪除；有訂單、購物車、評論或秘境分享引用的行程刪除回 409，請改用下架）、新增（依小分類顯示行程／餐廳／飯店子表單，圖片可上傳）、編輯（回填、換圖先打 `POST /admin/product/images` 取得網址再送 PATCH；既有房型的名稱不可修改）。覆蓋：`e2e/test_admin_products.py`（主線與編輯無變更存檔的參數化）。
4. **訂單**：列表（狀態多選、關鍵字＝訂單編號或會員 email、建立日期區間、分頁）、詳情（訂單、明細、付款紀錄、折扣、點數紀錄、會員資料）；`support`、`admin` 可退款與取消待付款訂單。會員在「我的訂單」可取消自己的待付款訂單。覆蓋：`e2e/test_admin_orders.py`、`e2e/test_member_center.py`。
5. **會員與角色**：列表（搜尋、角色篩選、分頁）、詳情、換角色（`admin` 專屬；不能改自己；被換的人重新整理後選單立即改變）。覆蓋：`e2e/test_admin_members.py`、`e2e/test_admin_access.py`。

## 附錄

### A. 變更檔案清單（`git diff --name-status`；證據檔另見 `docs/reports/evidence/phase-6a/`）

**總覽 repo**（起點 `473cfbe`；共 116 個檔案，其中 evidence 76 個〔含 final fix 之後 Task 19 新增的 `task-19-clean-ci-final.txt`、`matrix-final.xml`（總覽 `d1b4729`），以及 Task 20 新增的 `task-20-lock-order-line-check.txt`、final fix round 的 `task-20-red-keyword-control-chars.txt`、`task-20-keyword-mutation.txt`、final fix round 2 的 `task-20-red-country-region-control-chars.txt`、`task-20-country-region-mutation.txt`〕，其餘為下列檔案）：`refs.env`、`.env.example`；`db/seed-build/build_seed.py`、`db/seed-build/extra_seed.sql`、`db/seed/R__seed.sql`（seed：三個工作人員帳號、無折扣 NULL）；文件 `docs/lock-order.md`（§12–§15 與全檔行號核對）、`docs/db-contract.md`（V7、V8、`user_adminList` 與 seed 目標值）、`docs/superpowers/specs/2026-11-27-p6a-admin-core-design.md`（§13）、`docs/superpowers/plans/2026-11-27-p6a-admin-core.md`、`docs/reports/phase-6a.md`、`README.md`；測試新增 `tests/permission_table.py`、`tests/test_permissions.py`、`tests/test_permission_matrix.py`、`tests/test_admin_members.py`、`tests/test_admin_orders.py`、`tests/test_admin_products.py`、`tests/test_product_delete.py`、`tests/test_checkout_tour_lock.py`、`tests/test_order_cancel.py`、`tests/test_admin_keyword_control_chars.py`、`e2e/test_admin_access.py`、`e2e/test_admin_members.py`、`e2e/test_admin_orders.py`、`e2e/test_admin_products.py`、`e2e/fixtures/tour.png`；測試修改 `tests/conftest.py`、`tests/test_api_smoke.py`、`tests/test_build_seed.py`、`tests/test_google_login.py`、`tests/test_member_orders.py`、`tests/test_migrations.py`、`tests/test_product_routes.py`、`tests/test_seed.py`、`tests/test_trade_checkout.py`、`tests/test_trade_payment.py`、`tests/test_validator_sweep.py`、`e2e/conftest.py`、`e2e/test_member_center.py`、`e2e/test_member_flow.py`（逐條修改見 §1.13）。

**backend**（`2271138..fcf2ef5`，29 個檔案，+1403／−690）：新增 `migrations/V7__p6a_roles.sql`、`migrations/V8__p6a_no_discount_null.sql`、`src/middlewares/requirePermission.js`、`src/utils/permissions.js`、`src/utils/roles.js`、`src/utils/orderRead.js`、`src/utils/sqlText.js`、`src/utils/Validator/adminOrders_Validator.js`；修改 `src/controllers/{admin,cart,checkout,collection,discounts,orders,product,userinfo}.js`、`src/middlewares/{admin,orders,product}/index.js`、`src/routes/{admin,coupons,orders,product_admin,promotions}.js`、`src/utils/{resStatus,trade}.js`、`src/utils/Validator/{admin_Validator,paging_Validator,product_Validator}.js`。

**frontend**（`56c3a54..250b65e`，17 個檔案，+2164／−69）：新增 `src/layouts/AdminLayout.vue`、`src/utils/{adminMenu,adminOrder,adminProduct}.js`、`src/views/admin/manage/{memberDetailPage,membersPage,orderDetailPage,ordersPage,productFormPage,productsPage}.vue`；修改 `src/components/{FooterComponent,HeaderComponent}.vue`、`src/router/index.js`、`src/stores/userStore.js`、`src/utils/api.js`、`src/views/admin/manage/dashboardPage.vue`、`src/views/admin/userprofilePage.vue`。`AdminPlaceholderPage.vue`（建置中佔位元件）於 Task 4 新增（frontend `72d1f09`），沒有任何引用，已在 final fix round 刪除（`250b65e`），不在最終清單內。

### B. 已知限制與待辦

#### B.1 P6b 範圍（spec §1「不做」、§13 第 11、12 點）

- spec §13 第 11 點：已退款的優惠券訂單，後台詳情的 `discount.coupon` 為 null（`utils/trade.js:416` 的 `refundOrder` 退款時把 `user_coupon.order_id` 清成 NULL）；金額不受影響，`test_admin_order_detail_refunded_coupon_is_null_known_gap` 鎖定現況，修正時一併更新。
- spec §13 第 12 點：後台訂單列表「已逾時」篩選只含已結轉（`payment_status = 4`）的訂單；P6b 改為後端衍生狀態，結轉排程上線後兩者一致。
- `p6b=True` 的矩陣格：**0 格**（機制保留：`Endpoint.p6b`／`passed=None`）；P6b 修行為時照漂移規則更新 `ENDPOINTS`。仍屬「只代表守衛」的弱斷言格：`product.detail`（隨機 uuid 回 200，無法區分查無／有資料）、`coupons.get`（`"page" is not allowed`，訊息含 ASCII 引號與參數名，違反 GC11，動到該 middleware 時處理）。
- P6b 的功能：促銷、優惠券、異動通知的功能修正（含異動通知 PATCH 必回 400、優惠券 PATCH／DELETE 500）、自動下架與逾時排程、客服功能與 `serviceSetting.vue` 的 `v-html` 與雙層 Header、公開 FAQ（頁尾「常見問題」目前隱藏）、站內通知與寄送、等級升級、回饋比例輸出、中英國家對照。

#### B.2 P6a 後續事項（後端／前端的既有或新發現的行為問題；不在 Task 20 修，現象、位置與建議方向）

位置為 backend `1dfe631`（除另註）。之後的位移（以 `1dfe631` 的行號為準）：`admin_Validator.js` 第 56 行起 +1（`29f1794`）；`adminOrders_Validator.js` 第 29 行起 +1（`29f1794`）；`product_Validator.js` 第 684 行起共 +7（`29f1794` +1、`fcf2ef5` +6），例如本表 `product_Validator.js:696` 在 `fcf2ef5` 是 `:703`。

| # | 現象 | 位置 | 建議方向 |
|---|---|---|---|
| 1 | `notification` INSERT 遇行程剛被刪除（23503）回 500：`catch` 沒有處理 FK 違反 | `controllers/admin.js:140`（`post_Changeinfo`，`catch` 在 `:151`）、`controllers/promotion.js:107`（`catch` 在 `:131`） | 比照購物車與收藏轉 404 `查無此項目`（P6b 動到這兩個 controller 時一併處理） |
| 2 | 刪除商品、上下架的 middleware 以字串比對 `foundIds.includes(id)`，含大寫 UUID 的 `tour_ids` 回 404（`tour.tour_id` 是小寫） | `middlewares/product/index.js:436-437`（刪除；同寫法在 `:399-400` 的上下架，行為未驗證） | validator 層像 `user_ids` 一樣轉小寫，或比對時 `lowercase` |
| 3 | `POST /admin/product/add` 不分小分類都要求十張圖（`product_cover_image`、`feature_img1`…），新增表單仍需顯示十個圖片欄 | `middlewares/product/index.js:108-118`（`請提供以下圖片:`） | 依 `product_item` 決定必填圖欄；前端再跟著收斂 |
| 4 | `post_Product` 的驗證訊息含參數名與 ASCII 引號（例如 `「feature_img1」不可為空`、`「image」不可為空`），違反 GC11；編輯（PATCH）已改為中文不帶參數名，新增與編輯規則不對稱 | `utils/Validator/product_Validator.js:197`、`:366-370` 等逐項串接的訊息（`middlewares/product/index.js:254` 的 `post_Product`）；另上下架的 `patchTourProduct`（`:693` 起）的 `tour_ids` 訊息（`:695-697`，例如 `:696` 的 `tour_ids 至少需包含一個 UUID`）也含參數名（刪除的 schema `:712` 已是中文） | 比照編輯，改經 `userMessage()` |
| 5 | 大分類與小分類沒有交叉檢查（例如 `tourgroup` 配 `hotel` 可以建立），編輯時才以現值比對 | 新增：`controllers/product.js:614`（`post_admin_product`）；編輯比對：`controllers/product.js:1255-1266` | 新增時加 `type`／`item` 組合白名單 |
| 6 | 新增商品（POST）一次送兩筆同名房型不檢查；POST 失敗（例如 400 之後）已上傳的圖片不回收，PATCH 失敗同（沒有刪除圖片的 API） | `controllers/product.js:614` 起的 `post_admin_product`；`utils/firebaseUpload.js:36`（POST 的儲存目錄以商品名清理後命名） | 加同名檢查；補刪除 API 或失敗時回收 |
| 7 | 頭像上傳與 `uploadImageToFirebase` 仍直接用 `file.originalname` 組檔名：中文檔名亂碼、未清理 | `controllers/userProfile.js:98`、`utils/firebaseUpload.js:14` | 沿用 `controllers/product.js:1611-1644` 的 `cleanUploadName`／`fitUploadName` |
| 8 | 圖片儲存 key 的序號只限同一請求；跨請求同一毫秒的同名檔仍覆蓋；`safeKey` 只保留 `一-龥`（假名、韓文、重音字母變 `_`）；非白名單錯誤記兩次 log；`mimetype` 由 client 宣告；`next(err)` 分支沒有決定性測試 | `controllers/product.js:1647-1653`、`utils/storage/local.js:11`、`middlewares/product/index.js:52-69` | 視需求加隨機後綴、放寬字元集、驗檔頭（magic bytes） |
| 9 | 選單價格（`restaurant_menu.price`，double precision）不限整數，POST／PATCH 共用 | `utils/Validator/product_Validator.js:280` | 記錄即可（資料庫型別如此），若要限制整數需先確認業務 |
| 10 | 既有房型名稱超過 100 字的資料，編輯會被擋（400，僅開發資料可能出現）；`cart_item`／`order_item.room_type` 是 `VARCHAR(100)` | `utils/Validator/product_Validator.js:183` 註解、編輯 schema 的房型名稱上限 | 若有舊資料需先清理 |
| 11 | 刪除商品的 23503 防禦分支（鎖住 `tour` 之後不該再撞 FK）沒有測試（不可觸發）；`notification` 多列單句互等的死鎖為推定、未重現 | `controllers/product.js:1514-1517`；`docs/lock-order.md`「檢查結果」第 9 點 | 若 P6b 重寫 notification 路徑，改為同序鎖定 |
| 12 | `requirePermission([])` 傳入空陣列時 `perms` 為 `[[]]`（長度 1），不會在啟動時 throw，執行時必 403 | `middlewares/requirePermission.js:6-8` | 展平後再檢查長度 |
| 13 | **已實測並修正**：`keyword=%00`、`a%00b` 在 `GET /admin/members`、`/admin/orders`、`/admin/product` 三支列表皆回 500（PG 22021）；P6a final fix round 已修：三支的 `keyword` 以 `NO_CONTROL_CHARS`（`utils/Validator/paging_Validator.js`，`\u0000-\u001f`、`\u007f`）拒絕，回 400「關鍵字」含有不允許的字元（backend `29f1794`；紅燈總覽 `1c527e7`，`tests/test_admin_keyword_control_chars.py`；突變證據 `docs/reports/evidence/phase-6a/task-20-keyword-mutation.txt`）。**final fix round 2 補修**：reviewer 實測 `/admin/product` 的 `country`、`region`（P6a 才加進 schema）遇 NUL 也回 500（`?country=%00`、`?region=%00`、`?country=a%00b`）；已在 `getTourSearch` 加 `.pattern(NO_CONTROL_CHARS)`，訊息分欄位寫「「國家」含有不允許的字元」、「「地區」含有不允許的字元」（使用者看到的是哪個欄位有問題；backend `fcf2ef5`，紅燈總覽 `e729da1`，突變證據 `task-20-country-region-mutation.txt`）。前台兩支搜尋：reviewer 實測 `/user/product/search?page=1&keyword=%00`、`/user/home/search/products?keyword=%00` 都回 400，未動 | 位置為 `fcf2ef5`：`utils/Validator/admin_Validator.js:53`（`userinfoSchema`）、`adminOrders_Validator.js:26`、`product_Validator.js:678-685`（`country`、`region`）、`:687`（`keyword`，`getTourSearch`） | 無（已修） |
| 14 | `V7` 預檢的 `role IS NULL` 條件多餘（ledger 的 Task 1 觀察）；`permissionsOf`／`hasAnyPermission`／`STAFF_ROLES`／`Object.freeze` 沒有直接測試（由矩陣間接涵蓋） | `migrations/V7__p6a_roles.sql:9`；`utils/permissions.js` | 低優先，記錄 |
| 15 | `GET /admin/orders` 對含空字串的篩選參數（`payment_status`、`date_from`、`date_to`）回 400（`keyword` 允許空字串）；前端已一律省略空參數 | `utils/Validator/adminOrders_Validator.js`（`adminOrderListSchema`） | 後端也接受空字串，或維持現狀並在 API 文件註明 |
| 16 | 測試產生的會員中心頭像檔累積：每跑一次完整測試 `/usr/backend/uploads/userProfile` 約多 5 個檔（既有頭像測試不清理，Task 19 觀察，5 → 10） | `tests/`（既有頭像上傳測試）、`controllers/userProfile.js:98` | 測試結束清理；或頭像改用清理過的檔名後以前綴清除 |
| 17 | 後台頁面「頁尾常見問題」被隱藏、`serviceSetting.vue` 雙層 Header | frontend `src/components/FooterComponent.vue`、`serviceSetting.vue` | P6b 做公開 FAQ 時一併處理 |
| 18 | `middlewares/admin/index.js` 的 `:36`、`:120`、`:316`、`:349`、`:407` 仍直接回傳 Joi 原訊息（`postRefundOrder`、解除綁定的 `coupon_id` 等含參數名與 ASCII 引號），違反 GC11 | `middlewares/admin/index.js:36`、`:120`、`:316`、`:349`、`:407` | 改經 `userMessage()`，並加入 sweep（P6b 動到這些 middleware 時處理） |
| 19 | 新增商品表單在新後台 UI 會直接顯示 #3、#4 的含參數名訊息（例如 `「feature_img1」不可為空`）；#3 補充 | `middlewares/product/index.js:108-118`、`utils/Validator/product_Validator.js:197` 一帶 | 與 #3、#4 一併處理 |
| 20 | `ROLLBACK` 有三種寫法：直接 `await client.query('ROLLBACK')`（沒有保護，連線已斷時 `ROLLBACK` 自己拋出會蓋掉原錯誤）、`try/catch` 包起來、`finally` 內處理；沒有保護的寫法（`await client.query('ROLLBACK')` 直接呼叫，grep 核對）分兩類：(a) 在 `catch` 內呼叫，`ROLLBACK` 自己拋出時會蓋掉原錯誤：`controllers/product.js:798`（`post_admin_product`，交易自 `:628` 起）、`controllers/cart.js:76`、`:130`、`:185`；(b) 在 `try` 內提早結束時呼叫，拋出時會落進已有保護的 `catch`，變成 500，但不會蓋掉錯誤：`controllers/product.js:1245`、`:1420`、`:1466`、`:1481`。有保護的寫法：P6a 新增的上下架 `controllers/product.js:1436` 與刪除 `:1511`（`try { await client.query('ROLLBACK'); } catch`），另 `:1390-1392` 是 `try/catch` 加 `console.error`，也屬於有保護 | `controllers/product.js:628`／`:798`／`:1245`／`:1420`／`:1466`／`:1481`、`controllers/cart.js:76`／`:130`／`:185` | 統一成有保護的寫法（抽成 helper） |
| 21 | 編輯商品時不檢查標題重複（新增也沒有，規則缺口）；使用者裁決列為後續 | `controllers/product.js:1239` 起的 `patch_tourInfo` | 先決定規則（同大分類內？含已下架？），再補驗證與測試 |
| 22 | 前端收到 403 時不重新取得 `permissions`：後台權限在別處被改變後需重新整理頁面才生效（符合 spec §9.5 的設計，記錄即可） | frontend `src/utils/api.js:55` 起的 response interceptor、`src/stores/userStore.js` | 記錄即可；若要即時，可在 403 時重呼叫 `login/status` |
| 23 | `Joi.string().uri()` 沒有限制 scheme（接受 `javascript:`、`data:` 等），後台填入的連結與圖片網址若日後被前端以 `href` 或 `v-html` 呈現，有 stored XSS 風險（推定，未驗證前端是否有這類呈現） | `utils/Validator/product_Validator.js:609`、`:616-620`、`:635`、`:645`（編輯），`:194` 起（新增） | `.uri({ scheme: ['http', 'https'] })` |
| 24 | 刪除行程時不回收已上傳的圖片（資料列刪除、儲存的檔案留在 `uploads/products/`） | `controllers/product.js`（`delete_tourProduct`）、`utils/storage/local.js` | 補刪除 API 或刪除時依圖片網址回收 |
| 25 | 後台訂單列表的應付金額與列表不是同一個快照（推定，只影響顯示） | `controllers/admin.js:437`（後台列表逐筆 `computePayable(pool, …)`，與列表查詢不在同一個快照） | 同一查詢內計算，或記錄即可 |
| 26 | **同類問題，reviewer 已實測回 500、未修（P6b）**：`GET /admin/change-info` 的 `keyword`、`country`、`region`（要帶齊 `page`、`limit`、`lang` 才會進到 SQL）：`getChangeinfo`（`admin_Validator.js:110-117`）沒有定義這三個 key，`stripUnknown: true` 又讓它們通過驗證，controller 讀的是原始的 `req.query`（`middlewares/admin/index.js:209-222`、`controllers/admin.js:161-184`）；`GET /admin/promotions` 的 `country`、`region`、`keyword`（`promotion_Validator.js:37`、`:50`，`controllers/promotion.js:12-15`、`:17-29`）。含 NUL 時皆與 #13 同為 PG 22021 | `middlewares/admin/index.js:209-222`、`controllers/admin.js:161-184`、`admin_Validator.js:110-117`；`utils/Validator/promotion_Validator.js:37`、`:50`、`controllers/promotion.js:12-29` | P6b 動到這兩支列表時，比照 #13 加 `NO_CONTROL_CHARS` |

#### B.3 Task 20 延後事項的處理對照（ledger 的「deferred → Task 20」「Task 20 觀察」等）

分三類處理（Task 19 前置與 Task 20 brief 的裁決）：

1. **已在前置 round 修掉的測試項目**（總覽 `5c28383`、`59f18ad`，已逐條對 `git show 5c28383 59f18ad` 的 diff 確認）：Task 5 的 `test_members_keyword_backslash_is_literal` docstring（反斜線未跳脫實為 200 查無資料而非 500）；Task 12 的 `test_cancel_after_attempt_deadline_then_notify_does_not_revive`（700 秒寫死 → 比照 `utils/trade.js:7-10` 的 60–900 夾限與不合法回 600；`result_info` 改整串相等）；Task 14 的 `test_status_locks_tours_in_id_order` docstring 註明依賴 Seq Scan；Task 15 的 POST 失敗案例註解與 `_remove_upload_dir`（區分「目錄不存在」與 exec 失敗；成功案例斷言有刪到）；Task 16 的 `test_permission_matrix.py` 的 `product.delete` 行尾註解；Task 18 的來回切換小分類案例斷言 `/add` 400 訊息、房型圖 `images[0].json()` 改在點擊當下 `expect_response` 取得。
2. **文件／報告／證據的措辭或行號**（本輪修正）：lock-order 全檔行號與基準統一（總覽 `bc11396`，§12–§14 措辭並列句、§13 刪券方措辭、§15 子表 UPDATE 引用補全、「對應的測試」補上 `test_unbind_row_deleted_while_waiting_is_404`、`test_delete_deadlock_victim_rolls_back_connection`、`test_order_cancel.py` 的併發測試）；db-contract 的 `user_adminList` 一節、V8 測試分類、`:1234` 的 grep 盤點；spec §13 第 12 點寫入 4 的時機列全、第 14 點「終端鎖」措辭、第 15 點 (h) 重複語；證據檔補註（`835afd0`：Task 6 標註放錯段、Task 18 N1b、Task 19 耗時量法與 flyway 從 V1 套用、user 殘留查詢用詞、matrix.xml hostname 照實保留）。
3. **後端／前端的行為問題**：不修，列於 B.2。

#### B.4 契約（`docs/db-contract.md`）的行號：已核對與未核對的範圍

**Task 20 已逐條對 backend `1dfe631` 的內容核對並更新**（`admin_Validator` 的行號以 `29f1794` 為準：該檔第 56 行起較 `1dfe631` +1，之後 `fcf2ef5` 沒有再動這個檔）：
- §3 C 組共通觀察的 admin 路由與 `user.role` 相關條目：路徑前綴（`server.js:97`、`:100`、`:123`）、「`role` 的值與大小寫」整段與其角色表（`controllers/userinfo.js:107,236`、`:27`、`:206`；`utils/roles.js:26`；`admin_Validator.js:6–9`、`:90–92`）、「安全問題」條（P1 當時的漏洞，已標註 P2 已修與 P6a 的 `requirePermission`，行號換算成 `1dfe631`）、「UUID 版本檢查補充」條（`admin_Validator.js:12–19`、`:66–69`、`:84–98`、`:101–103`，`middlewares/admin/index.js:35`、`:71`、`:119`）、「各表寫入／讀取來源索引」的 `controllers/collection.js:75-79`、`:119-122`。
- §3 `user_adminList` 一節（`controllers/admin.js`、`middlewares/admin/index.js`、`routes/admin.js`、`controllers/userinfo.js`、`controllers/userProfile.js` 的引用逐條核對）。
- §4.2 (a)、(b) 兩列中的 `admin_Validator.js`、`routes/admin.js:26`、`controllers/admin.js:59`、`controllers/userinfo.js:105`、`controllers/admin.js:57-58`。
- `user_couponList` 一節的 `grep '\.discount'` 盤點（`:1234` 一帶，重跑）與 `controllers/admin.js`／`middlewares/admin/index.js` 的 `user_coupon` 讀寫位置（`:1213` 一帶）；`discount_type` 相關的 seed 說明、`orders.discount_price` 的歷史敘述（標註 P4 之後的寫入位置 `utils/trade.js:342-345`）、V8 節。
- V7、V8 兩節（P6a 新增）。
- 以 `grep -n "discount_type" docs/db-contract.md` 找到的 8 處都已看過；其中 `checkout.js:155`、`:165` 是 P1 當時的行號（P4 之後折扣改由 `computePayable` 計算），只加註不換算。

**未核對**：§1 A 組、§2 B 組、§3 C 組其他 view（`user_favorite`、`user_orders`、`user_order_item`）與 §4 其餘段落的「使用位置」「讀取位置」引用（數百條，涵蓋 `controllers/product.js`、`checkout.js`、`cart.js`、`home.js` 等），它們是 P1 起草、經 P2–P5 局部更新的值；例如 `server.js` 在 P6a 沒有改動，契約內引用的 `server.js:87`、`:90`、`:111` 在 P6a 之前就已與程式不符（現為 `:97`、`:100`、`:123`，已改）。可用 `docs/lock-order.md` 的核對方法（blame → backend commit → hunk 換算；對 P1 當時的 backend commit 逐條還原，且必須逐條目視，因為換算會在 P1 當時就已錯的引用上給出錯的值）機械重核，建議另開一個整理 Task。

#### B.5 主對話與使用者裁決（2026-12-03）

1. **契約全面核對（原 Step 2 的涵蓋範圍）**：契約只核對了 B.4「已核對」所列的段落，其餘（數百條）引用未核對。使用者裁決：列為後續事項，不在 P6a 處理。理由：改測試就要重跑乾淨環境，代價高、效益小。
2. **測試檔的 5 項延後項目**：Task 1 的 `_insert_user` 固定信箱可加 uuid 後綴；Task 3 的 status 測試只抓「解碼 token 拿 role」、Google 只測新會員（既有工作人員以 Google 登入未測）；Task 13 的 `test_member_center.py:247-250` force click 段鑑別力低；Task 4 的 `red-fix1.txt` 留舊測試名；Task 1 的 `permissionsOf` 等無直接測試（B.2 #14）。使用者裁決：列為後續事項，不在 P6a 處理，理由同第 1 項。
3. **`keyword=%00`**：已在 final fix round 實測並修正，見 B.2 #13。
4. **`matrix.xml`、`matrix-final.xml` 的 `hostname`**：照實保留（見 §3.3）。
5. **只出現在 ledger 的數字**：已標「ledger」（例如 §3.3 的前置預跑 359s）。
6. **§0「審查」列**：已補（整條分支雙審的結論與 final fix round）。
