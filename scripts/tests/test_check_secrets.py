"""check_secrets.py 與 secret_patterns.py 的測試。假 token 一律在執行期拼接，原始碼不含完整的 JWT 字面值。"""
import subprocess
import sys
from pathlib import Path

import pytest

import secret_patterns as sp

SCRIPT = Path(__file__).resolve().parents[1] / "check_secrets.py"


def fake_jwt() -> str:
    return "ey" + "J" + "hbGciOiJIUzI1NiJ9" + "." + "a1b2c3d4e5f6g7h8i9j0" + "." + "k1l2m3n4o5p6q7r8s9t0"


def names(line: str) -> set:
    return {n for n, _ in sp.scan_line(line)}


# ---- 規則 ----

def test_jwt_full_detected():
    assert "jwt" in names(f"token = '{fake_jwt()}'")


def test_jwt_truncated_detected():
    assert "jwt" in names("x " + fake_jwt()[:40] + "...")


def test_jwt_boundary_ignores_embedded_word():
    assert not names("xx" + "ey" + "J" + "hbGciOiJIUzI1NiJ9abcdef")  # 前一字元是字母，不是邊界


def test_jwt_short_text_not_flagged():
    assert not names("ey" + "J" + "short")


def test_bearer_detected():
    assert "bearer" in names("Authorization: Bearer " + "abcdef0123456789abcdef")


@pytest.mark.parametrize("line", [
    "Authorization: Bearer ***",
    "Bearer <redacted>",
    "headers = {'Authorization': 'Bearer <JWT 已遮蔽>'}",
    "Bearer ${token}",
    "Bearer token",
])
def test_bearer_masked_not_flagged(line):
    assert not names(line)


def test_private_key_sendgrid_google():
    assert "private-key" in names("-----BEGIN " + "RSA PRIVATE KEY-----")
    assert "private-key" in names("-----BEGIN " + "PRIVATE KEY-----")
    assert "sendgrid" in names("SG" + "." + "a" * 22 + "." + "b" * 43)
    assert "google-client-secret" in names("GOCSPX" + "-" + "abcDEF123_-xyz")


def test_allow_marker_skips():
    assert not names(f"{fake_jwt()}  # secret-scan: allow")


@pytest.mark.parametrize("path,expected", [
    (".env", "env-file"),
    ("sub/.env.local", "env-file"),
    ("a/b/server.pem", "pem-file"),
    ("id.key", "key-file"),
    (".env.example", None),
    ("docs/.env.production.example", None),
    ("README.md", None),
    ("environment.py", None),
])
def test_filename_rules(path, expected):
    assert sp.filename_rule(path) == expected


def test_scrub_replaces_bearer_and_truncated_jwt():
    out = sp.scrub(f"{{'Authorization': 'Bearer {fake_jwt()}'}} and {fake_jwt()[:30]}")
    assert "ey" + "J" not in out
    assert "Bearer ***" in out


# ---- CLI（檔案、--staged、--range） ----

def run(args, cwd, stdin=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True, input=stdin)


class Repo:
    def __init__(self, path, git):
        self.path, self.git = path, git

    def __truediv__(self, name):
        return self.path / name


@pytest.fixture
def repo(tmp_path):
    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=tmp_path, check=True,
                       capture_output=True)

    git("init", "-q", "-b", "main")
    (tmp_path / "ok.txt").write_text("hello\n")
    git("add", "ok.txt")
    git("commit", "-q", "-m", "init")
    return Repo(tmp_path, git)


def test_file_mode_hit_and_masked_output(tmp_path):
    f = tmp_path / "leak.txt"
    f.write_text("a\nline " + fake_jwt() + "\n")
    r = run([str(f)], tmp_path)
    assert r.returncode == 1
    assert "leak.txt:2" in r.stdout and "[jwt]" in r.stdout
    assert fake_jwt()[:12] not in r.stdout + r.stderr  # 只顯示前 4 字元


def test_file_mode_clean_and_allow(tmp_path):
    f = tmp_path / "ok.txt"
    f.write_text("Authorization: Bearer ***\n" + fake_jwt() + "  secret-scan: allow\n")
    assert run([str(f)], tmp_path).returncode == 0


def test_stdin_mode(tmp_path):
    assert run(["-"], tmp_path, stdin=fake_jwt()).returncode == 1
    assert run(["-"], tmp_path, stdin="nothing here").returncode == 0


def test_staged_blocks_added_line_only(repo):
    (repo / "n.txt").write_text("x\n" + fake_jwt() + "\n")
    repo.git("add", "n.txt")
    r = run(["--staged"], repo.path)
    assert r.returncode == 1 and "n.txt:2" in r.stdout


def test_staged_ignores_removed_and_untouched_lines(repo):
    (repo / "old.txt").write_text(fake_jwt() + "\n")
    # 已存在於 HEAD 的洩漏：只看新增行，刪除它不應被擋
    repo.git("add", "-f", "old.txt")
    repo.git("commit", "-q", "-m", "old")
    (repo / "old.txt").write_text("clean\n")
    repo.git("add", "old.txt")
    assert run(["--staged"], repo.path).returncode == 0


def test_staged_blocks_env_filename_but_not_example(repo):
    (repo / ".env").write_text("A=1\n")
    (repo / ".env.example").write_text("A=\n")
    repo.git("add", "-f", ".env", ".env.example")
    r = run(["--staged"], repo.path)
    assert r.returncode == 1
    assert ".env  [env-file]" in r.stdout and ".env.example" not in r.stdout


def test_staged_blocks_empty_env_file(repo):
    (repo / ".env").write_text("")
    repo.git("add", "-f", ".env")
    assert run(["--staged"], repo.path).returncode == 1


def test_range_finds_token_removed_in_later_commit(repo):
    (repo / "e.txt").write_text(fake_jwt() + "\n")
    repo.git("add", "e.txt")
    repo.git("commit", "-q", "-m", "leak")
    (repo / "e.txt").write_text("clean\n")
    repo.git("add", "e.txt")
    repo.git("commit", "-q", "-m", "fix")
    r = run(["--range", "HEAD~2..HEAD"], repo.path)
    assert r.returncode == 1 and "e.txt:1" in r.stdout
    assert run(["--range", "HEAD..HEAD"], repo.path).returncode == 0


def test_range_root_commit_included(repo):
    assert run(["--range", "HEAD"], repo.path).returncode == 0
