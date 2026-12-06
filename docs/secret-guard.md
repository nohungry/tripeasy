# Secret 防護

pytest 紅燈輸出會存成證據檔並 commit 到 public repo。斷言失敗時，pytest 的 `where` 行會把傳進函式的 headers
整個印出，登入 JWT 因此外洩過（P6a 的紅燈證據檔）。下面四層各自獨立，任一層失守還有下一層。

## 四層機制

1. **源頭遮蔽**：`tests/conftest.py` 的 `auth_header()` 回傳 `MaskedHeaders`（`tests/secret_mask.py`，dict 子類別），
   repr 把 `Bearer <token>` 顯示成 `Bearer ***`；requests 照常使用，實際送出的值不變。
2. **報告安全網**：`pytest_runtest_makereport` hook（`tests/conftest.py` 與 `e2e/conftest.py` 都有註冊）在測試失敗時，
   把失敗報告與 captured output 裡所有 JWT 樣式字串（含截斷的）與 `Bearer <token>` 換成 `***`。
   `{**auth_header(u), ...}` 這類會轉成普通 dict 的寫法由這一層擋住。
3. **commit／push 掃描**：`scripts/check_secrets.py`（標準庫）。`.githooks/pre-commit` 掃暫存區新增的行與檔名；
   `.githooks/pre-push` 逐 commit 掃這次新推出的範圍。偵測 JWT、`Bearer` token、私鑰、SendGrid、Google `GOCSPX-`，
   以及 `.env`、`.env.*`（`*.example` 除外）、`*.pem`、`*.key` 檔名。命中時只印前幾個字元並 exit 1。
   規則集中在 `scripts/secret_patterns.py`，第 2 層與第 3 層共用同一份 regex。
4. **Claude Code hook**：`.claude/hooks/guard_git_bypass.py`（由 `.claude/settings.json` 註冊為 Bash 的 PreToolUse）
   擋下 `git commit／push --no-verify`、`git commit -n`、`git -c core.hooksPath=...`，以及把 `core.hooksPath`
   改成非 `.githooks` 的值或取消。這層只看指令結構，不掃描內容。

## 新 clone 必做

```bash
git config core.hooksPath .githooks
```

`core.hooksPath` 存在本機的 `.git/config`，不會隨 clone 帶過來；沒設定的話第 3 層不會執行。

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
