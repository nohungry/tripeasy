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
    # here-string（<<<）不是 heredoc，不能把後面的行吞掉
    "tr a b <<<hello\ngit commit --no-verify -m x",
    # shell 保留字與前綴
    "if true; then git commit -n -m x; fi",
    "while true; do git commit -n -m x; done",
    "for i in 1 2; do git push --no-verify; done",
    "{ git commit -n -m x; }",
    "! git commit -n -m x",
    "time git commit -n -m x",
    "timeout 5 git commit -n -m x",
    "timeout -s KILL 5 git commit -n -m x",
    "nice -n 5 git commit -n -m x",
    "sudo -u root git commit -n -m x",
    "echo x | xargs git commit -n -m",
    "env -i FOO=1 git commit -n -m x",
    "env -u FOO git push --no-verify",
    # shell -c 的合併短旗標
    "bash -lc 'git commit --no-verify -m x'",
    "sh -ec 'git commit -n -m x'",
    "bash -o pipefail -c 'git push --no-verify'",
    "bash -xc \"if true; then git commit -n -m x; fi\"",
    # --gpg-sign 的值必須用 = 黏著，下一個 token 不是它的值
    "git commit --gpg-sign -n -m x",
    # 解析失敗（例如註解裡的撇號）時，fallback 也要抓 -n
    "git commit -n -m x # it's a test",
    "git commit -anm x # it's",
    # 其他設定 core.hooksPath 的寫法
    "git --config-env=core.hooksPath=FOO commit -m x",
    "git --config-env core.hooksPath=FOO push",
    "git config --remove-section core",
    "git config --global --remove-section core",
    "git config --rename-section core other",
    "git config --remove-section --global core",
    "git config --remove-section -f .git/config core",
    # git 2.46 的子指令形式
    "git config remove-section core",
    "git config rename-section core other",
    "git config --global remove-section core",
    "git config remove-section -f .git/config core",
    # 刻意的保守誤擋：未加引號的 echo 參數看起來就是指令，guard 不分辨（見 docs/secret-guard.md「已知誤擋」）
    "echo git commit -n",
    # 含 - 的 heredoc 標記：結束標記之後的指令仍要檢查
    "git commit -F - <<'END-TAG'\nmsg\nEND-TAG\ngit commit -n -m y",
    # 註解之外的指令仍要擋；引號內的 # 不是註解
    "git commit -n -m 'a # b'",
    "git commit -m x # ok\ngit commit -n -m y",
    "echo a#b; git commit -n -m x",
    # 註解裡的反斜線不是續行：下一行是新指令
    "git status # note \\\ngit commit -n -m y",
    "git commit \\\n  -m x \\\n  --no-verify",
    # 沒把握就不去註解：含 $(、反引號、$'、${ 或反斜線時，# 不當成註解
    'git commit -m "$(printf "fix #12")" --no-verify',
    'echo "$(echo "x # y")"; git commit -n -m x',
    "git commit -m fix\\ #1 --no-verify",
    "echo $'a\\' # ' ; git commit -n -m x",
    "echo a\\\n#b ; git commit -n -m x",
    "git commit -m fix\\ #12 -n",
    "echo $'\\'' x '  #  ' ; git commit -n -m y",
    "echo ${x:- #}; git commit -n -m y",
    # 已知誤擋：註解內提到繞過字樣（guard 不去註解，註解與指令一視同仁）
    "git status  # then git commit -n is forbidden",
    "# git commit 不能帶 -n",
    "git add a && git commit -m 'x' && git log -n 3 # it's done",
    "ls # git commit -n",
    "git status # git push --no-verify",
    # 解析失敗（註解有撇號）且指令含 $(、${、反斜線等：fallback 也要擋
    "git config core.hooksPath \"$(mktemp -d)\"  # don't keep this",
    "git push --no-ver origin \"$(git branch --show-current)\" # CI's slow",
    "git commit --no-verif -am \"$(cat msg.txt)\" # it's wip",
    "git config --unset core.hooksPath # ${x} it's",
    "git commit --no-ver -m x # don't use \\",
    # 註解中的 <<TAG 不是 heredoc，後面的行不能被吞掉
    "echo ${HOME} # see <<EOF\ngit commit -n -m x",
    "echo \\a # see <<EOF\ngit commit -n -m x",
    "echo ${HOME} # see <<EOF\ngit commit -n -m x\nEOF",
    "echo `date` # use cat <<EOF here\ngit commit --no-verify -m x",
    # 其他
    "(( 1 # )); git commit -n -m x",
    "git commit --no-ver -m x ;# it's",
    # 解析失敗（註解有撇號）且指令含 git 與 commit／push／config：直接擋
    "git commit -m x -n; git push # it's wip",
    "git commit -n&&git push # it's wip",
    "(git commit -n) # it's wip",
    "git commit -an& # it's",
    "git commit -n|cat # it's",
    "git commit -vn>/dev/null # it's",
    "git commit -nm\"x\" # it's wip",
    "git commit \"-n\" # it's wip",
    "git commit \"--no\"-verify # it's wip",
    "git commit -n\\\n -m x # \"x",
    # 已知誤擋：註解內有撇號導致無法解析，即使指令本身無害（見 docs/secret-guard.md）
    "git config --get core.hooksPath # it's ok",
    # heredoc 標記判斷不準的形狀：找不到完全相符的結束行就一個字都不刪，後面的指令照常檢查
    "echo 'a\\nb' # <<EOF\ngit commit -n -m x",
    "cat <<E.F\nx\nE.F\ngit commit -n -m x",
    "cat <<E\"OF\"\nx\nEOF\ngit commit -n -m x",
    "echo \"<<X\"\ngit commit -n -m y",
    "echo $((x<<y))\ngit commit -n -m z",
    "cat <<EOF#c\nbody\nEOF#c\ngit commit -n -m x",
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
    # here-string 後面接含引號的內容：不能被誤判成 heredoc 而吞掉前半段
    "cat <<<hi\necho 'x\nhi\necho \"git commit --no-verify\" '",
    "if true; then git commit -m x; fi",
    "nice -n 5 git commit -m x",
    "timeout 5 git log -n 3",
    "bash -lc 'git status'",
    "git commit --gpg-sign -m x",
    "git commit --gpg-sign=ABCD -m x",
    "git config --remove-section user",
    "git config --remove-section --global user",
    "git --config-env=user.name=NAME commit -m x",
    "git config remove-section user",
    "git config rename-section user other",
    # 註解裡的 <<EOF 不能被當成 heredoc 起點而吞掉後面的行
    "git status # <<EOF\ngit log -n 3",
    # 只是「提到」的資料：引號、heredoc、其他指令的參數
    "git commit -m \"$(cat <<'EOF'\n內含 --no-verify 與 -n\nEOF\n)\"",
    "git commit -F - <<'END-TAG'\ngit commit -n\nEND-TAG\ngit log -n 3",
    "git log --grep 'commit -n'",
    "grep -rn \"git commit -n\" docs/",
    "gh pr create --body \"...git push --no-verify...\"",
    "cat docs/secret-guard.md",
    "git commit -m \"fix #12\" && git log -n 3",
    "git add -A && git commit -m \"fix: x (#12)\" && git log -n 1",
    "git commit -m \"fix: x\" && git log -n 3 --format=\"%h #%s\"",
    "git commit -m \"docs: 說明 --no-verify (#12)\"",
    "git commit -m \"docs: guard 說明 core.hooksPath (#12)\"",
    "git config core.hooksPath .githooks && echo \"# done\"",
    "git config --get core.hooksPath; echo \"# done\"",
    "sed -n '/^#/p' .githooks/pre-commit",
    "grep -n \"#!/\" .githooks/pre-commit",
    "git commit -m \"$(cat <<'EOF'\nfix: 修正 #12\nEOF\n)\"",
    "gh pr create --title x --body \"$(cat <<'EOF'\n## Summary\n- git push --no-verify 會被擋\nEOF\n)\"",
    # 註解內的撇號剛好成對時，後面的指令會被當成引號內容（已知限制，見 docs/secret-guard.md）
    "echo a ;# it's\ngit commit -n -m x # it's",
    "echo a # it's\ngit commit -n;\n# don't",
    "gh pr create --title \"fix #12\" --body \"$(cat <<'EOF'\n- git push --no-verify 會被擋\nEOF\n)\"",
    "git log -n 3 --format='%h %s' # recent commits",
    "uv run pytest -n 4",
]


@pytest.mark.parametrize("command", BLOCKED)
def test_blocked(command):
    r = run(command)
    assert r.returncode == 2, command
    assert r.stderr.strip(), "阻擋時必須在 stderr 說明原因"
    assert "非預期錯誤" not in r.stderr, "必須是判斷命中，不是 fail-closed 的例外攔截"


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


def test_unexpected_exception_fails_closed(monkeypatch, capsys):
    """解析本身出錯（非預期例外）時要 exit 2 並說明原因；JSON 壞掉、非 Bash 工具仍然放行。"""
    import importlib.util
    import io

    spec = importlib.util.spec_from_file_location("guard_probe", GUARD)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(guard, "check_command", boom)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})))
    assert guard.main() == 2
    assert "RuntimeError" in capsys.readouterr().err
