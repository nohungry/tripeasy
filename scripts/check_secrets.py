#!/usr/bin/env python3
"""掃描 secret（JWT、Bearer token、私鑰、SendGrid、Google client secret、敏感檔名）。只用標準庫。

用法：
  check_secrets.py --staged            掃 git diff --cached 新增的行與檔名（pre-commit）
  check_secrets.py --range <rev>...    逐 commit 掃範圍內新增的行與檔名（pre-push）
  check_secrets.py <檔案>...           掃整個檔案；檔名為 - 時讀 stdin
命中時印「位置 [規則] 遮蔽片段」並 exit 1；沒有命中 exit 0。行內含 `secret-scan: allow` 則放行。
"""
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from secret_patterns import filename_rule, scan_line  # noqa: E402

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
UNKNOWN_PATH = "<未知路徑>"
PREFIX_ARGS = ("--src-prefix=a/", "--dst-prefix=b/")  # 不受 diff.mnemonicPrefix／diff.noprefix 影響
MERGES = "--diff-merges=first-parent"  # merge commit 預設不輸出 diff；掃它相對第一個 parent 的變更
_ESCAPES = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, '"': 34, "\\": 92}


def mask(s: str) -> str:
    return f"{s[:4]}***(len={len(s)})"


def git(*args: str) -> str:
    # 取 bytes 自己解碼：text=True 會把 \r 轉成 \n（universal newlines），改變行的切分
    proc = subprocess.run(["git", "-c", "core.quotepath=off", *args], capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        sys.stderr.write(f"check_secrets: git {' '.join(args)} 失敗：{err}\n")
        sys.exit(2)
    return proc.stdout.decode("utf-8", errors="replace")


def unquote_c(s: str):
    """解析 git 的 C-style 引號字串（含前後的雙引號）；格式不對回傳 None。"""
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        return None
    body, out, i = s[1:-1], bytearray(), 0
    while i < len(body):
        ch = body[i]
        if ch == '"':
            return None  # 未跳脫的引號
        if ch != "\\":
            out += ch.encode("utf-8")
            i += 1
            continue
        i += 1
        if i >= len(body):
            return None
        e = body[i]
        if e in _ESCAPES:
            out.append(_ESCAPES[e])
            i += 1
        elif e in "01234567":
            digits = body[i:i + 3]
            if len(digits) < 3 or any(d not in "01234567" for d in digits):
                return None
            out.append(int(digits, 8) & 0xFF)
            i += 3
        else:
            return None
    return out.decode("utf-8", errors="replace")


def parse_new_path(rest: str) -> str:
    """`+++ ` 之後的部分 → 路徑；/dev/null 或解析不了都回傳 UNKNOWN_PATH（內容仍會掃）。"""
    rest = rest.rstrip("\r")
    if rest.startswith('"'):
        name = unquote_c(rest.rstrip("\t"))  # 含空白的檔名，git 會在結尾引號後再補一個 tab
        if name is None:
            return UNKNOWN_PATH
    else:
        name = rest.split("\t")[0]  # git 對含空白的檔名會在尾端補一個 tab
    if name.startswith("b/"):
        return name[2:]
    return UNKNOWN_PATH if name == "/dev/null" else (name or UNKNOWN_PATH)


def added_lines(diff: str):
    """解析 unified diff，產生 (path, 行號, 內容)。

    以 `diff --git` 為檔案邊界；`---`／`+++` 只在 `diff --git` 之後、第一個 `@@` 之前才是檔頭。
    hunk 內依 `@@ -a,b +c,d @@` 的行數計數，計數範圍內的行一律是內容。
    任何解析不確定（路徑解不出、hunk 標頭怪異）都選擇多掃，位置標為未知，不會靜默略過。
    """
    path, lineno = UNKNOWN_PATH, 0
    old_left = new_left = 0
    counting = True  # False：hunk 標頭解不出來，改成「+ 開頭就掃」直到下一個邊界
    in_hunk = False
    for raw in diff.split("\n"):
        if in_hunk and counting and old_left <= 0 and new_left <= 0 and not raw.startswith("\\"):
            in_hunk = False  # 計數用完：這行不再是 hunk 內容
        if in_hunk and (raw.startswith("diff --git ") or (not counting and raw.startswith("@@"))):
            in_hunk = False  # 計數與實際不符，或標頭解不出時：邊界優先
        if in_hunk:
            if raw.startswith("\\"):
                continue  # "\ No newline at end of file" 不計入行數
            if raw.startswith("+"):
                yield path, lineno, raw[1:]
                lineno += 1
                new_left -= 1
            elif raw.startswith("-"):
                old_left -= 1
            else:  # context 行（空白開頭，或被 diff.suppressBlankEmpty 縮成空字串）
                lineno += 1
                old_left -= 1
                new_left -= 1
            continue
        if raw.startswith("diff --git "):
            path, lineno = UNKNOWN_PATH, 0
        elif raw.startswith("+++ "):  # 只會出現在 diff --git 之後、第一個 @@ 之前（hunk 內已在上面處理）
            path = parse_new_path(raw[4:])
        elif raw.startswith("@@"):
            m = HUNK.match(raw)
            if m:
                lineno = int(m.group(3))
                old_left = int(m.group(2)) if m.group(2) is not None else 1
                new_left = int(m.group(4)) if m.group(4) is not None else 1
                counting = True
            else:
                lineno, counting = 0, False
            in_hunk = True


def findings_for_lines(diff: str, label: str = ""):
    for path, lineno, text in added_lines(diff):
        for rule, hit in scan_line(text):
            yield f"{label}{path}:{lineno}", rule, hit


def findings_for_names(names, label: str = ""):
    for name in names:
        rule = filename_rule(name)
        if rule:
            yield f"{label}{name}", rule, Path(name).name


def names_of(output: str):
    return [n for n in output.split("\0") if n]


def scan_staged():
    yield from findings_for_names(names_of(git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRT")))
    yield from findings_for_lines(git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--text", "--no-textconv", *PREFIX_ARGS, "--diff-filter=ACMRT"))


def scan_range(rev_args):
    commits = git("rev-list", "--reverse", *rev_args).split()
    for c in commits:
        label = f"{c[:8]} "
        yield from findings_for_names(
            names_of(git("diff-tree", "--root", "-r", "--no-commit-id", "--name-only", "-z", MERGES, "--diff-filter=ACMRT", c)),
            label)
        yield from findings_for_lines(
            git("diff-tree", "--root", "-r", "-p", "-U0", "--no-color", "--no-ext-diff", "--text", "--no-textconv", *PREFIX_ARGS, MERGES,
                "--diff-filter=ACMRT", c),
            label)


def scan_text(name: str, text: str):
    for i, line in enumerate(text.splitlines(), 1):
        for rule, hit in scan_line(line):
            yield f"{name}:{i}", rule, hit


def scan_files(paths):
    for p in paths:
        if p == "-":
            yield from scan_text("<stdin>", sys.stdin.buffer.read().decode("utf-8", errors="replace"))
            continue
        yield from findings_for_names([p])
        try:
            data = Path(p).read_bytes()
        except OSError as e:
            sys.stderr.write(f"check_secrets: 讀不到 {p}：{e}\n")
            continue
        yield from scan_text(p, data.decode("utf-8", errors="replace"))


def main(argv) -> int:
    if argv[:1] == ["--staged"] and len(argv) == 1:
        found = scan_staged()
    elif argv[:1] == ["--range"] and len(argv) >= 2:
        found = scan_range(argv[1:])
    elif argv and (argv[0] == "-" or not argv[0].startswith("--")):
        found = scan_files(argv)
    else:
        sys.stderr.write(__doc__)
        return 2
    count = 0
    for where, rule, hit in found:
        count += 1
        print(f"{where}  [{rule}]  {mask(hit)}")
    if count:
        print(f"check_secrets: 發現 {count} 筆疑似 secret，已中止。確定是誤報時，在該行加上 `secret-scan: allow`。",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
