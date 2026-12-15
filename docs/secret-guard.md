# Secret 防護

先講結論：第 4 層的 Claude Code hook 是減速帶，不是安全邊界。

pytest 紅燈輸出會存成證據檔並 commit 到 public repo。斷言失敗時，pytest 的 `where` 行會把傳進函式的 headers
整個印出，登入 JWT 因此外洩過（P6a 的紅燈證據檔）。下面四層各自獨立，任一層失守還有下一層。

## 四層機制

1. **源頭遮蔽**：`tests/conftest.py` 的 `auth_header()` 回傳 `MaskedHeaders`（`tests/secret_mask.py`，dict 子類別），
   repr 把 `Bearer <token>` 顯示成 `Bearer ***`；requests 照常使用，實際送出的值不變。
2. **報告安全網**：`pytest_runtest_makereport` hook（`tests/conftest.py` 與 `e2e/conftest.py` 都有註冊）在測試失敗時，
   把失敗報告的訊息、traceback、funcargs／locals 與經過 pytest report 的 captured output sections（含通過測試的，`-rA`／`-rP` 會印出；`-s` 時不經過 report）裡的
   JWT 樣式字串與 `Bearer <token>` 換成 `***`。被 pytest 截成「頭...尾」的也處理：頭段達 20 字元的連尾段一起遮；頭段不足或完全消失時，遮掉 `...` 後面緊接、24 字元以上且同時含數字與大寫字母的 base64url 長串（可含 `.` 分段），並遮掉殘留的短 `eyJ` 頭段（5 字元以上，連同 `...`／`***` 之後相連的 base64url 與 `.` 字元）。
   已知限制：這是形狀判斷，不是保證。token 被 pytest 截斷時，輸出可能殘留 token 的一小段（頭段碎片，或「頭...尾」中沒被辨識的尾段；
   實測 token 夾在長字串之間的 list 形狀最多殘留 23 字元的簽章尾段），這些殘留沒有測試斷言上限，`assert token == "x"` 的摘要行也可能殘留片段；
   token 緊接在其他英數字之後（例如 `"ppp" + token` 組成的字串，`eyJ` 前面不是邊界）則不被辨識，會完整外洩。
   所以第 3 層的掃描仍是必要的後盾，commit 前務必讓它跑。
   `{**auth_header(u), ...}` 這類會轉成普通 dict 的寫法由這一層擋住。
   涵蓋範圍僅限上述欄位；collect error、skip reason、junitxml 輸出不在其中。
3. **commit／push 掃描**：`scripts/check_secrets.py`（標準庫）。`.githooks/pre-commit` 掃暫存區新增的行與檔名；
   `.githooks/pre-push` 逐 commit 掃這次新推出的範圍。偵測 JWT、`Bearer` token、私鑰、SendGrid、Google `GOCSPX-`（只認這些樣式，不是任意 secret），
   以及 `.env`、`.env.*`（`*.example` 除外）、`*.pem`、`*.key` 檔名。命中時只印前幾個字元並 exit 1。merge commit 掃它相對第一個 parent 的變更。
   規則集中在 `scripts/secret_patterns.py`，第 2 層與第 3 層共用同一份 regex。
   CI（`.github/workflows/ci.yml`）也會用 `git ls-files -z | xargs -0 python3 scripts/check_secrets.py` 掃 HEAD 的 tracked 檔案（不含歷史）。
   已知限制：UTF-16 編碼的檔案掃不到。
   另外 `scripts/ci.sh` 每次都會呼叫 `scripts/init_env.sh`，由腳本判斷：沒有 `.env` 時從 `.env.example` 產生並自動換成隨機 `JWT_SECRET`；既有 `.env` 的值與範例相同則只警告、不改動。
4. **Claude Code hook**：`.claude/hooks/guard_git_bypass.py`（由 `.claude/settings.json` 註冊為 Bash 的 PreToolUse）
   擋下 `git commit／push --no-verify`（含可唯一辨識的縮寫）、`git commit -n`、`git -c core.hooksPath=...`／`--config-env=core.hooksPath=...`，
   以及把 `core.hooksPath` 改成非 `.githooks` 的值、取消，或 `git config --remove-section／--rename-section core`（含 git 2.46 的 `remove-section`／`rename-section` 子指令形式）。
   這層只看指令結構，不掃描內容；每一段指令中任何位置的 git token 都會檢查（涵蓋 `if`／`then`／`do`、`timeout`、`nice`、`sudo`、`xargs`、`env` 等前綴）；`bash -lc`、`sh -ec` 這類含 `c` 的合併旗標視為 `-c`。
   一般指令的引號參數（如 `echo 'git commit -n'`、`grep "git commit -n"`）在 shlex 解析成功時視為單一 token，不算指令，不會被擋；
   但 `bash -c '...'` 的引號內容會當成指令檢查。
   guard 不去除 `#` 註解，註解與指令一視同仁。heredoc 內文只在「找得到與標記完全相符的結束行，且同一行 `<<` 之前沒有 `#`」時才略過，
   任一條件不成立就一個字都不刪，整段照常檢查。
   shlex 解析失敗（引號不成對等，多半是註解內有撇號）時，先對原始指令做字串判斷
   （含 `git`，且含 `--no-v` 開頭的長旗標、`hooksPath`、`--config-env`、`remove-section`／`rename-section`，或含 `commit` 且有含 `n` 的短旗標就擋），
   字串判斷沒擋到時，只要含 `git` 且含 `commit`、`push` 或 `config` 任一個字就直接擋，訊息提示「指令無法解析（多半是註解內有撇號），請移除註解或撇號後重試」。
   這條路徑下，引號內的內容也會被當成字串檢查。

**guard 只是減速帶，不是安全邊界。** 它擋的是「不小心」與慣性，不是惡意：直接編輯 `.git/config`、改檔案、
`GIT_CONFIG_*` 環境變數、`eval`／反引號、alias 等都擋不住。真正的防線是第 1～3 層與人工審查。

已知誤擋（刻意保守）：未加引號的指令中「提到」繞過字樣也會被擋，例如 `echo git commit -n`（guard 無法分辨 echo 的參數是不是指令）；
加上引號（`echo 'git commit -n'`）即可。

已知誤擋（註解）：guard 不去除註解，`#` 之後提到繞過字樣一樣會被擋，
例如 `git status # 不要 git commit -n`、`ls # git commit -n`；拿掉註解或拆成兩個指令即可。

已知誤擋（註解內有撇號導致無法解析）：註解內只有單一個撇號時 shlex 解析失敗，只要指令含 `git` 與 `commit`、`push` 或 `config`，就會直接擋下，
例如 `git config --get core.hooksPath # it's ok`、`git commit -m x # it's wip`；拿掉註解或撇號即可。

已知限制（以下皆實測仍會放行）：
- 引號或算術展開中的 `<<`，且後面剛好有一行與標記相同的行時，會被當成 heredoc，中間的行被略過而漏判。
  例如 `echo "<<X"`、`echo $((1<<X))`、`echo "a << b"` 後面接 `git commit -n -m y`，再接單獨一行 `X`（或 `b`）。
- 註解內的撇號剛好成對時，後面的指令會被當成引號內容：例如 `echo a ;# it's` 換行接 `git commit -n -m x # it's`，
  或 `echo a # it's` 換行接 `git commit -n;` 再換行接 `# don't`，guard 放行，但 bash 會執行中間那行真正的 `git commit -n`。
- heredoc 標記含 `.`，且後面剛好有同名的短結束行時，會被當成 heredoc 而略過中間的行：
  例如 `cat <<E.F` 換行 `E.F` 換行 `git commit -n -m x` 換行 `E`（標記只取到 `E`，bash 實際的結束標記是 `E.F`）。
- `eval '...'`、alias、`sh` 讀 stdin 等間接執行不檢查。

## 新 clone 必做

```bash
git config core.hooksPath .githooks
```

`core.hooksPath` 存在本機的 `.git/config`，不會隨 clone 帶過來；沒設定的話第 3 層不會執行。

## 紅燈證據怎麼存

存證據檔時不要搭配 `-s`（關掉 capture）或 `--log-cli-level`：這兩個會讓輸出繞過 pytest 的 report，
不經過第 2 層的遮蔽，直接寫到終端。commit 前仍會被第 3 層掃，但別依賴它。

## 手動掃描

```bash
python3 scripts/check_secrets.py --staged          # 暫存區
python3 scripts/check_secrets.py --range origin/main..HEAD
python3 scripts/check_secrets.py path/to/file ...  # 整個檔案；檔名 - 表示 stdin
git ls-files -z | xargs -0 python3 scripts/check_secrets.py   # 全部 tracked 檔案
```

## 放行誤報

在該行加上註記 `secret-scan: allow`（任何註解語法皆可），掃描器會略過那一行。檔名規則（`.env` 等）沒有行內放行，
真要提交請改檔名（例如 `.env.example`）。不要用 `--no-verify`，第 4 層也會擋。

## 已經外洩的 secret

從 git 歷史移除不等於安全：公開過的 token 一律視為已外洩，要換掉（本專案是換 `.env` 的 `JWT_SECRET` 並重建服務）。

## pre-push 遇到歷史外洩

pre-push 只掃「這次新推出」的範圍：新分支與既有分支都用 `--not --remotes`（排除所有 remote-tracking ref；
既有分支另外排除遠端的舊 sha，即 `<local sha> --not <remote sha> --remotes`），所以 merge 進來、已在遠端的舊 commit 不會被重掃。
merge commit 本身仍掃它相對第一個 parent 的變更，merge 時帶進尚未修掉的外洩一樣會擋。
若遠端 sha 本機沒有，會印出「請先 git fetch」並退回新分支的邏輯。
遠端上既有的歷史外洩（例如 `09a331a`、`3676d74`）只要本機有對應的 remote-tracking ref 就不在範圍內；
本機沒有任何 remote-tracking ref（例如 `git init` 後 `git remote add` 卻從沒 fetch）時排除不了任何東西，
會掃到這些舊 commit 而被擋，處理方式是先 `git fetch` 再 push，不要用 `--no-verify`（第 4 層也會擋）。外洩的 secret 本身仍要換掉。
若自己的新 commit 命中：把 token 從檔案移除，用 `git commit --amend` 或 rebase 改掉該 commit，不要只在後面補一個刪除的 commit
（掃描是逐 commit 的，後面刪掉也一樣會擋）。
