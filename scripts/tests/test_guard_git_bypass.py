"""guard_git_bypass.py（Claude Code PreToolUse hook）：餵 JSON 到 stdin，驗證 exit code。"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parents[2] / ".claude" / "hooks" / "guard_git_bypass.py"


def run(command, tool="Bash"):
    payload = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    return subprocess.run([sys.executable, str(GUARD)], input=payload, capture_output=True, text=True)


BLOCKED = [
    "git commit --no-verify -m x",
    "git commit -m x --no-verify",
    "git commit --no-verif -m x",
    "git commit -n -m x",
    "git commit -nm 'x'",
    "git commit -anm 'x'",
    "git commit -m x -n",
    "git push --no-verify",
    "git push origin main --no-verify",
    "git -c core.hooksPath=/dev/null commit -m x",
    "git -c core.hookspath=/tmp/h push",
    "git -C sub -c core.hooksPath=/x commit -m x",
    "git config core.hooksPath /tmp/x",
    "git config --local core.hooksPath ''",
    "git config --global core.hooksPath ~/hooks",
    "git config --unset core.hooksPath",
    "git config --unset-all core.hooksPath",
    "git config set core.hooksPath /tmp/x",
    "git add -A && git commit --no-verify -m x",
    "cd /tmp; git commit -n -m x",
    "echo hi | git commit -F - -n",
    "FOO=1 git commit --no-verify -m x",
    "/usr/bin/git commit --no-verify -m x",
    "bash -c 'git commit --no-verify -m x'",
    "git commit -m 'unterminated --no-verify",  # 解析失敗時的保守判斷
    "git add x\ngit commit --no-verify -m x",
    "cd /tmp\ngit commit -n -m x",
    "git commit \\\n  --no-verify -m x",
    "git commit -F - <<'E'\nmsg\nE\ngit commit -n -m y",
]

ALLOWED = [
    "git commit -m x",
    "git commit -am 'fix: 說明 --no-verify 的行為'",
    "git commit -m '-n'",
    "git commit -m x -S",
    "git commit -F msg.txt",
    "git push",
    "git push -n",
    "git push --dry-run origin main",
    "git log -n 5 && git commit -m x",
    "git commit -m x && grep -n foo file",
    "git log -n 3",
    "head -n 5 file; git push",
    "git config core.hooksPath .githooks",
    "git config core.hooksPath",
    "git config --get core.hooksPath",
    "git config --get-all core.hooksPath",
    "git config get core.hooksPath",
    "git config user.name x",
    "git -c user.name=x commit -m x",
    "git status",
    "ls -n",
    "echo 'git commit --no-verify'",
    "git commit -q -F - <<'E'\ndocs: 說明 -n 與 --no-verify 的行為\nE",
    "git commit -F - <<'E'\nmsg\nE\ngit log -n 3",
    "git commit -F - <<-EOF\n\tgit commit -n\n\tEOF",
    "git commit -m 'line1\n-n line2'",
    "",
]


@pytest.mark.parametrize("command", BLOCKED)
def test_blocked(command):
    r = run(command)
    assert r.returncode == 2, command
    assert r.stderr.strip(), "阻擋時必須在 stderr 說明原因"


@pytest.mark.parametrize("command", ALLOWED)
def test_allowed(command):
    r = run(command)
    assert r.returncode == 0, (command, r.stderr)


def test_non_bash_tool_ignored():
    assert run("git commit --no-verify", tool="Write").returncode == 0


@pytest.mark.parametrize("raw", ["", "not json", "[]", '{"tool_name": "Bash"}', '{"tool_name": "Bash", "tool_input": {}}'])
def test_malformed_input_does_not_block(raw):
    r = subprocess.run([sys.executable, str(GUARD)], input=raw, capture_output=True, text=True)
    assert r.returncode == 0
