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

HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,\d+)? @@")


def mask(s: str) -> str:
    return f"{s[:4]}***(len={len(s)})"


def git(*args: str) -> str:
    proc = subprocess.run(["git", "-c", "core.quotepath=off", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        sys.stderr.write(f"check_secrets: git {' '.join(args)} 失敗：{proc.stderr.strip()}\n")
        sys.exit(2)
    return proc.stdout


def added_lines(diff: str):
    """解析 unified diff，產生 (path, 行號, 內容)。"""
    path, lineno = None, 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            p = raw[4:].split("\t")[0]
            path = p[2:] if p.startswith("b/") else None  # /dev/null（刪除）→ None
        elif raw.startswith("@@"):
            m = HUNK.match(raw)
            lineno = int(m.group(1)) if m else 0
        elif raw.startswith("+") and path is not None:
            yield path, lineno, raw[1:]
            lineno += 1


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
    yield from findings_for_names(names_of(git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR")))
    yield from findings_for_lines(git("diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--diff-filter=ACMR"))


def scan_range(rev_args):
    commits = git("rev-list", "--reverse", *rev_args).split()
    for c in commits:
        label = f"{c[:8]} "
        yield from findings_for_names(
            names_of(git("diff-tree", "--root", "-r", "--no-commit-id", "--name-only", "-z", "--diff-filter=ACMR", c)),
            label)
        yield from findings_for_lines(
            git("diff-tree", "--root", "-r", "-p", "-U0", "--no-color", "--no-ext-diff", "--diff-filter=ACMR", c),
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
        if b"\0" in data[:8192]:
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
