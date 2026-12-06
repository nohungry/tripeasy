"""`.githooks/pre-push`：在暫存 repo 建 bare remote，以 stdin 餵入 <local ref> <local sha> <remote ref> <remote sha>。

暫存 repo 沒有掃描器，所以把 hook 與 scripts 複製進去（untracked）；hook 會 cd 到 toplevel 跑相對路徑的 scripts/。
假 token 在執行期拼接。
"""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ZERO = "0" * 40


def fake_jwt() -> str:
    return "ey" + "J" + "hbGciOiJIUzI1NiJ9" + "." + "a1b2c3d4e5f6g7h8i9j0" + "." + "k1l2m3n4o5p6q7r8s9t0"


class Env:
    def __init__(self, work: Path, bare: Path):
        self.work, self.bare = work, bare

    def git(self, *a):
        r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=self.work,
                           check=True, capture_output=True, text=True)
        return r.stdout.strip()

    def commit(self, name, text):
        (self.work / name).write_text(text)
        self.git("add", "-f", name)
        self.git("commit", "-q", "-m", name)
        return self.git("rev-parse", "HEAD")

    def hook(self, lines, remote="origin"):
        stdin = "".join(" ".join(parts) + "\n" for parts in lines)
        return subprocess.run(["bash", ".githooks/pre-push", remote, str(self.bare)], cwd=self.work, input=stdin,
                              capture_output=True, text=True)


@pytest.fixture
def env(tmp_path):
    bare, work = tmp_path / "remote.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    work.mkdir()
    e = Env(work, bare)
    e.git("init", "-q", "-b", "main")
    (work / ".githooks").mkdir()
    shutil.copy(ROOT / ".githooks" / "pre-push", work / ".githooks" / "pre-push")
    (work / "scripts").mkdir()
    for f in ("check_secrets.py", "secret_patterns.py"):
        shutil.copy(ROOT / "scripts" / f, work / "scripts" / f)
    e.git("remote", "add", "origin", str(bare))
    # 歷史外洩：已存在於 origin/main 的 commit（本分支的 push 不該被它擋住）
    e.old_leak = e.commit("old.txt", fake_jwt() + "\n")
    e.git("push", "-q", "origin", "main")
    e.git("fetch", "-q", "origin")
    return e


def test_normal_range_clean_passes_and_leak_blocks(env):
    base = env.git("rev-parse", "HEAD")
    clean = env.commit("c.txt", "clean\n")
    r = env.hook([("refs/heads/main", clean, "refs/heads/main", base)])
    assert r.returncode == 0, r.stderr
    leak = env.commit("l.txt", fake_jwt() + "\n")
    r = env.hook([("refs/heads/main", leak, "refs/heads/main", base)])
    assert r.returncode == 1 and "l.txt:1" in r.stdout


def test_new_branch_ignores_history_already_on_remote(env):
    env.git("checkout", "-q", "-b", "feat")
    head = env.commit("n.txt", "clean\n")
    r = env.hook([("refs/heads/feat", head, "refs/heads/feat", ZERO)])
    assert r.returncode == 0, r.stdout + r.stderr


def test_new_branch_ignores_remote_history_whatever_the_remote_argument_is(env):
    """hook 不使用 $1（remote 名稱或 URL 都一樣），範圍只看 sha 與 --remotes；傳 URL 也不能退化成掃整段歷史。"""
    env.git("checkout", "-q", "-b", "feat")
    head = env.commit("n.txt", "clean\n")
    r = env.hook([("refs/heads/feat", head, "refs/heads/feat", ZERO)], remote=str(env.bare))
    assert r.returncode == 0, r.stdout + r.stderr


def _existing_branch_merged_with_old_leak(env):
    """遠端 main 的歷史有舊外洩（old_leak）、之後已被移除；遠端已有 feat（與 main 無共同祖先）。
    本地把 origin/main merge 進 feat：merge commit 相對第一個 parent 的變更是乾淨的，但第二個 parent 那側含舊外洩 commit。
    回傳 (遠端 feat sha, merge sha)。"""
    env.git("rm", "-q", "old.txt")
    env.git("commit", "-q", "-m", "remove old leak")
    env.git("push", "-q", "origin", "main")
    env.git("checkout", "-q", "--orphan", "feat")
    base = env.commit("f.txt", "clean\n")
    env.git("push", "-q", "origin", "feat")
    env.git("fetch", "-q", "origin")
    env.git("merge", "-q", "--allow-unrelated-histories", "--no-edit", "origin/main")
    return base, env.git("rev-parse", "HEAD")


def test_existing_branch_merging_history_already_on_remote_passes(env):
    base, merged = _existing_branch_merged_with_old_leak(env)
    r = env.hook([("refs/heads/feat", merged, "refs/heads/feat", base)])
    assert r.returncode == 0, r.stdout + r.stderr


def test_existing_branch_new_leak_after_merge_still_blocks(env):
    base, _ = _existing_branch_merged_with_old_leak(env)
    leak = env.commit("l.txt", fake_jwt() + "\n")
    r = env.hook([("refs/heads/feat", leak, "refs/heads/feat", base)])
    assert r.returncode == 1 and "l.txt:1" in r.stdout


def test_new_branch_new_leak_blocks(env):
    env.git("checkout", "-q", "-b", "feat")
    head = env.commit("n.txt", fake_jwt() + "\n")
    r = env.hook([("refs/heads/feat", head, "refs/heads/feat", ZERO)])
    assert r.returncode == 1 and "n.txt:1" in r.stdout


def test_delete_ref_is_skipped(env):
    r = env.hook([("(delete)", ZERO, "refs/heads/old", env.git("rev-parse", "HEAD"))])
    assert r.returncode == 0, r.stderr


def test_unknown_remote_sha_falls_back_with_hint(env):
    unknown = "1234567890abcdef1234567890abcdef12345678"
    head = env.commit("c.txt", "clean\n")
    r = env.hook([("refs/heads/main", head, "refs/heads/main", unknown)])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "git fetch" in r.stderr


def test_unknown_remote_sha_still_scans_new_commits(env):
    unknown = "1234567890abcdef1234567890abcdef12345678"
    head = env.commit("l.txt", fake_jwt() + "\n")
    r = env.hook([("refs/heads/main", head, "refs/heads/main", unknown)])
    assert r.returncode == 1 and "l.txt:1" in r.stdout
