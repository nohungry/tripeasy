#!/usr/bin/env python3
"""Claude Code PreToolUse hook：擋下繞過 git hooks 的 Bash 指令（只用標準庫）。

stdin 是 hook 的 JSON（tool_name、tool_input.command）；要阻擋時 exit 2 並把原因寫到 stderr，
Claude Code 會把 stderr 回給模型。其他情況一律 exit 0。這個 hook 只看「指令的結構」，不掃描內容。

阻擋：
  git commit / git push 帶 --no-verify（含可唯一辨識的縮寫）
  git commit 帶 -n（含 -nm、-anm 這類合併旗標；不影響 git push -n 的 dry-run，也不影響其他指令的 -n）
  git -c core.hooksPath=... commit / push
  git config core.hooksPath <非 .githooks 的值>，以及 --unset / --unset-all / unset core.hooksPath
  git --config-env=core.hooksPath=...、git config --remove-section / --rename-section core（含 2.46 子指令形式）
每一段指令中「任何位置」的 git token 都會檢查（涵蓋 if/then/do、timeout、nice、sudo、xargs、env 等前綴）；
bash -lc、sh -ec 這類含 c 的合併旗標視為 -c。shell 註解（引號外、位於 token 開頭的 #）與 heredoc 內文不檢查；
但指令含 `$(`、反引號、`$'`、`${` 或任何反斜線時對引號邊界沒把握，完全不去註解（寧可誤擋）。解析本身出錯時 fail-closed（exit 2）。
這只是減速帶，不是安全邊界：直接改 .git/config 或檔案不在它的範圍內。
"""
import json
import os
import re
import shlex
import sys

SAFE_HOOKS_PATH = ".githooks"
SEPARATORS = {"&&", "||", ";", ";;", "|", "|&", "&", "(", ")", "\n"}
SHELLS = {"sh", "bash", "zsh", "dash"}
COMMIT_ARG_LONG = {"--message", "--file", "--author", "--date", "--template", "--reuse-message", "--reedit-message",
                   "--fixup", "--squash", "--cleanup", "--trailer", "--pathspec-from-file"}  # --gpg-sign 的值必須用 = 黏著
COMMIT_ARG_SHORT = set("mFCct")      # 後面（同一個 token 剩餘字元，或下一個 token）是旗標的值
COMMIT_OPTARG_SHORT = set("uS")      # 值只能黏在後面，例如 -uno、-SKEYID
GIT_GLOBAL_WITH_VALUE = {"-C", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix",
                         "--config-env"}


def split_segments(tokens):
    seg = []
    for t in tokens:
        if t in SEPARATORS:
            if seg:
                yield seg
            seg = []
        else:
            seg.append(t)
    if seg:
        yield seg


HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_-]*)\1")


UNSURE_MARKERS = ("$(", "`", "$'", "${", "\\")


def can_strip_comments(command: str) -> bool:
    """含命令替換、反引號、ANSI-C 引號、參數展開或任何反斜線時，引號／註解的邊界沒把握：完全不去註解（寧可誤擋）。"""
    return not any(m in command for m in UNSURE_MARKERS)


def strip_comments(text: str) -> str:
    """去掉 shell 註解：不在引號內、前面是空白或行首的 `#` 到行尾（換行保留）。反斜線跳脫與引號狀態會被追蹤。"""
    out, i, n, quote = [], 0, len(text), None
    while i < n:
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif ch == quote:
                quote = None
        elif ch == "\\" and i + 1 < n:
            out.append(ch + text[i + 1])
            i += 1
        elif ch in "'\"":
            quote = ch
            out.append(ch)
        elif ch == "#" and (i == 0 or text[i - 1] in " \t\n"):
            while i < n and text[i] != "\n":
                i += 1
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def strip_heredocs(command: str, strip: bool = False) -> str:
    """去掉 heredoc 內文（<<EOF、<<-'EOF' 到結束標記那一行），它是資料，不是指令。"""
    lines, out, i = command.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        for tag in [m.group(2) for m in HEREDOC.finditer(strip_comments(line) if strip else line)]:
            while i < len(lines) and lines[i].strip() != tag:
                i += 1
            i += 1  # 跳過結束標記那一行
    return "\n".join(out)


def tokenize(command: str):
    # 反斜線換行是續行；其餘換行是指令分隔（shlex 會把它當空白，不先處理就會把多行併成同一個指令）
    # 順序：heredoc → 註解 → 續行；有沒有把握去註解以原始指令判斷（含特殊語法就完全不去）
    strip = can_strip_comments(command)
    command = strip_heredocs(command, strip)
    if strip:
        command = strip_comments(command)
    command = command.replace("\\\n", " ").replace("\n", " ; ")
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    return list(lex)


def is_hooks_path_key(s: str) -> bool:
    return s.lower() == "core.hookspath"


def check_git(args):
    """args 是 `git` 之後的 token。回傳阻擋原因或 None。"""
    hooks_override = False
    i = 0
    while i < len(args):
        t = args[i]
        if t == "--config-env" and i + 1 < len(args):
            if is_hooks_path_key(args[i + 1].split("=", 1)[0]):
                hooks_override = True
            i += 2
        elif t.startswith("--config-env="):
            if is_hooks_path_key(t.split("=", 2)[1]):
                hooks_override = True
            i += 1
        elif t == "-c" and i + 1 < len(args):
            if is_hooks_path_key(args[i + 1].split("=", 1)[0]):
                hooks_override = True
            i += 2
        elif t.startswith("-c") and len(t) > 2 and not t.startswith("--"):
            if is_hooks_path_key(t[2:].split("=", 1)[0]):
                hooks_override = True
            i += 1
        elif t in GIT_GLOBAL_WITH_VALUE:
            i += 2
        elif t.startswith("-"):
            i += 1
        else:
            break
    if i >= len(args):
        return None
    sub, rest = args[i], args[i + 1:]
    if sub in ("commit", "push"):
        if hooks_override:
            return f"git -c core.hooksPath=... {sub} 會換掉專案的 git hooks（.githooks）"
        return check_commit_push(sub, rest)
    if sub == "config":
        return check_config(rest)
    return None


def check_commit_push(sub, rest):
    i = 0
    while i < len(rest):
        t = rest[i]
        i += 1
        if t == "--":
            break
        if t.startswith("--"):
            name = t.split("=", 1)[0]
            if len(name) >= len("--no-v") and "--no-verify".startswith(name):
                return f"git {sub} --no-verify 會跳過 pre-commit／pre-push 的 secret 掃描"
            if sub == "commit" and "=" not in t and name in COMMIT_ARG_LONG:
                i += 1
        elif t.startswith("-") and len(t) > 1 and sub == "commit":
            for j, ch in enumerate(t[1:], start=1):
                if ch == "n":
                    return "git commit -n 等同 --no-verify，會跳過 pre-commit 的 secret 掃描"
                if ch in COMMIT_OPTARG_SHORT:
                    break
                if ch in COMMIT_ARG_SHORT:
                    if j == len(t) - 1:
                        i += 1
                    break
    return None


def check_config(rest):
    words, skip = [], False  # 非旗標的 token（旗標與 -f 的值要跳過）
    for t in rest:
        if skip:
            skip = False
        elif t in ("-f", "--file", "--blob"):
            skip = True
        elif not t.startswith("-"):
            words.append(t)
    if any(t in ("--remove-section", "--rename-section") for t in rest):
        section = words[:1]  # 旗標形式：第一個非旗標的 token 就是區段名
    elif words[:1] in (["remove-section"], ["rename-section"]):
        section = words[1:2]  # git 2.46 的子指令形式
    else:
        section = []
    if section and section[0].lower() == "core":
        return "刪除或改名 core 區段會連 core.hooksPath 一起拿掉，停用專案的 git hooks（.githooks）"
    flags_unset = any(t in ("--unset", "--unset-all") for t in rest)
    read_only = any(t.startswith("--get") or t in ("--list", "-l") for t in rest)
    positional, skip = [], False
    for t in rest:
        if skip:
            skip = False
        elif t in ("-f", "--file", "--blob"):
            skip = True
        elif not t.startswith("-"):
            positional.append(t)
    mode = None
    if positional and positional[0] in ("set", "get", "unset", "list"):
        mode, positional = positional[0], positional[1:]
    keys = [k for k, t in enumerate(positional) if is_hooks_path_key(t)]
    if not keys:
        return None
    if flags_unset or mode == "unset":
        return "取消 core.hooksPath 會停用專案的 git hooks（.githooks）"
    if read_only or mode == "get":
        return None
    k = keys[0]
    if k + 1 < len(positional) and positional[k + 1].rstrip("/") != SAFE_HOOKS_PATH:
        return f"core.hooksPath 只能是 {SAFE_HOOKS_PATH}，不可改成其他值"
    return None


SHELL_C_FLAG = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")  # -c、-lc、-ec 等


def check_tokens(tokens, depth=0):
    for seg in split_segments(tokens):
        for i, t in enumerate(seg):
            prog = os.path.basename(t)
            if prog == "git":
                reason = check_git(seg[i + 1:])
                if reason:
                    return reason
            elif prog in SHELLS and depth < 3:
                for j in range(i + 1, len(seg) - 1):
                    if SHELL_C_FLAG.match(seg[j]):
                        reason = check_command(seg[j + 1], depth + 1)
                        if reason:
                            return reason
                        break
    return None


def check_command(command: str, depth=0):
    try:
        tokens = tokenize(command)
    except ValueError:
        # 解析失敗（引號不成對等）：退回保守的字串判斷，用原始指令（不去註解）
        if re.search(r"\bgit\b", command) and re.search(r"\b(commit|push)\b", command):
            if re.search(r"--no-verify|core\.hooksPath\s*=", command, re.I):
                return "指令無法解析，且含有繞過 git hooks 的字樣"
            if re.search(r"\bcommit\b", command) and re.search(r"(?<!\S)-[A-Za-z]*n[A-Za-z]*(?!\S)", command):
                return "指令無法解析，且含有 git commit -n 的字樣"
        return None
    return check_tokens(tokens, depth)


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0  # 不是合法的 hook JSON：不是這個 hook 能判斷的事
    if not isinstance(data, dict) or data.get("tool_name") != "Bash":
        return 0
    command = (data.get("tool_input") or {}).get("command")
    if not isinstance(command, str):
        return 0
    try:
        reason = check_command(command)
    except Exception as e:  # noqa: BLE001 - fail-closed：判斷過程出錯寧可擋下
        sys.stderr.write(f"已阻擋：guard 解析指令時發生非預期錯誤（{type(e).__name__}: {e}），無法確認安全。"
                         "請簡化指令或回報給使用者。\n")
        return 2
    if reason:
        sys.stderr.write(
            f"已阻擋：{reason}。\n"
            "專案用 .githooks 的 pre-commit／pre-push 掃描 secret（見 docs/secret-guard.md），"
            "不能用 --no-verify、-n 或改 core.hooksPath 繞過。\n"
            "若掃描器誤報，請在該行加上 `secret-scan: allow`；其他情況請回報給使用者決定。\n"
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
