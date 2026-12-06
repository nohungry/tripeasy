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


def test_range_root_commit_included(tmp_path):
    """root commit 本身含 token 時，--range 要抓到（不能只是『沒東西』而通過）。"""
    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=tmp_path, check=True,
                       capture_output=True)

    git("init", "-q", "-b", "main")
    (tmp_path / "root.txt").write_text("r " + fake_jwt() + "\n")
    git("add", "root.txt")
    git("commit", "-q", "-m", "root")
    r = run(["--range", "HEAD"], tmp_path)
    assert r.returncode == 1 and "root.txt:1" in r.stdout


def test_staged_old_line_with_token_untouched_only_clean_line_added(repo):
    """舊行含 token 但沒被修改，只在旁邊新增乾淨行：不應被擋（只掃新增行）。"""
    (repo / "old.txt").write_text(fake_jwt() + "\n")
    repo.git("add", "-f", "old.txt")
    repo.git("commit", "-q", "-m", "old")
    (repo / "old.txt").write_text(fake_jwt() + "\nclean line\n")
    repo.git("add", "old.txt")
    assert run(["--staged"], repo.path).returncode == 0


# ---- diff 解析的穩健性 ----

def stage_bytes(repo, name, data: bytes):
    (repo / name).write_bytes(data)
    repo.git("add", "-f", "--", name)


@pytest.mark.parametrize("sep", ["\r", "\x0c", "\x0b", "\x1c", "\x1d", "\x1e", "\u0085", "\u2028", "\u2029"])
def test_staged_control_char_does_not_split_line(repo, sep):
    stage_bytes(repo, "c.txt", ("progress" + sep + "Bearer " + fake_jwt() + "\n").encode())
    r = run(["--staged"], repo.path)
    assert r.returncode == 1 and "c.txt:1" in r.stdout


def test_range_control_char_does_not_split_line(repo):
    stage_bytes(repo, "c.txt", ("progress\rBearer " + fake_jwt() + "\n").encode())
    repo.git("commit", "-q", "-m", "c")
    r = run(["--range", "HEAD~1..HEAD"], repo.path)
    assert r.returncode == 1 and "c.txt:1" in r.stdout


@pytest.mark.parametrize("first", ["++ cmd", "-- cmd", "++ b/other.txt", "@@ -1 +1 @@", "diff --git a/x b/x"])
def test_staged_content_looking_like_header_does_not_hide_later_lines(repo, first):
    stage_bytes(repo, "x.txt", (first + "\nmid\n" + fake_jwt() + "\n").encode())
    r = run(["--staged"], repo.path)
    assert r.returncode == 1 and "x.txt:3" in r.stdout


def test_staged_modified_file_removed_line_looking_like_header(repo):
    stage_bytes(repo, "m.txt", b"-- old\nkeep\n")
    repo.git("commit", "-q", "-m", "m")
    stage_bytes(repo, "m.txt", ("keep\n" + fake_jwt() + "\n").encode())
    r = run(["--staged"], repo.path)
    assert r.returncode == 1 and "m.txt:2" in r.stdout


def test_staged_later_file_still_scanned_after_header_lookalike(repo):
    stage_bytes(repo, "a.txt", b"++ cmd\n")
    stage_bytes(repo, "b.txt", (fake_jwt() + "\n").encode())
    r = run(["--staged"], repo.path)
    assert r.returncode == 1 and "b.txt:1" in r.stdout


@pytest.mark.parametrize("cfg", [["diff.mnemonicPrefix", "true"], ["diff.noprefix", "true"]])
def test_staged_ignores_user_diff_prefix_config(repo, cfg):
    repo.git("config", *cfg)
    stage_bytes(repo, "p.txt", ("x\n" + fake_jwt() + "\n").encode())
    r = run(["--staged"], repo.path)
    assert r.returncode == 1 and "p.txt:2" in r.stdout


def test_range_ignores_user_diff_prefix_config(repo):
    repo.git("config", "diff.mnemonicPrefix", "true")
    repo.git("config", "diff.noprefix", "true")
    stage_bytes(repo, "p.txt", (fake_jwt() + "\n").encode())
    repo.git("commit", "-q", "-m", "p")
    r = run(["--range", "HEAD~1..HEAD"], repo.path)
    assert r.returncode == 1 and "p.txt:1" in r.stdout


@pytest.mark.parametrize("name", ['we"ird.txt', "back\\slash.txt", "tab\there.txt", "sp ace.txt", "中文.txt", 'we"ird name.txt'])
def test_staged_special_filenames_are_scanned_with_real_path(repo, name):
    stage_bytes(repo, name, ("x\n" + fake_jwt() + "\n").encode())
    r = run(["--staged"], repo.path)
    assert r.returncode == 1
    assert f"{name}:2" in r.stdout, r.stdout.replace(fake_jwt(), "")


def test_unparseable_quoted_header_still_scans_content():
    import check_secrets as cs

    diff = 'diff --git a/x b/x\n--- a/x\n+++ "b/bad\\qq\n@@ -0,0 +1,2 @@\n+ok\n+' + fake_jwt() + "\n"
    rows = list(cs.added_lines(diff))
    assert [(r[1], r[2] == fake_jwt()) for r in rows] == [(1, False), (2, True)]
    assert rows[0][0] == cs.UNKNOWN_PATH


def test_malformed_hunk_header_still_scans_content():
    import check_secrets as cs

    diff = "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ garbage @@\n+" + fake_jwt() + "\n"
    assert [r[2] == fake_jwt() for r in cs.added_lines(diff)] == [True]


def test_range_merge_commit_own_changes_are_scanned(tmp_path):
    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=tmp_path, check=True,
                       capture_output=True)

    git("init", "-q", "-b", "main")
    (tmp_path / "a").write_text("a\n")
    git("add", "a")
    git("commit", "-q", "-m", "a")
    git("checkout", "-q", "-b", "feat")
    (tmp_path / "f").write_text("f\n")
    git("add", "f")
    git("commit", "-q", "-m", "f")
    git("checkout", "-q", "main")
    (tmp_path / "m").write_text("m\n")
    git("add", "m")
    git("commit", "-q", "-m", "m")
    git("merge", "--no-ff", "--no-commit", "feat")
    (tmp_path / "evil.txt").write_text(fake_jwt() + "\n")  # 只在 merge commit 本身引入
    git("add", "evil.txt")
    git("commit", "-q", "-m", "merge")
    r = run(["--range", "HEAD~1..HEAD"], tmp_path)
    assert r.returncode == 1 and "evil.txt:1" in r.stdout


# ---- 繞過 diff 文字輸出的手法：type change、含 NUL 的檔案、.gitattributes 的 -diff ----

def _setup_symlink_to_file(repo):
    (repo / "link").symlink_to("ok.txt")
    repo.git("add", "link")
    repo.git("commit", "-q", "-m", "symlink")
    (repo / "link").unlink()
    (repo / "link").write_text("x\n" + fake_jwt() + "\n")  # symlink 改成一般檔（type change）
    repo.git("add", "link")


def _setup_nul(repo):
    stage_bytes(repo, "nul.dat", b"\0\n" + fake_jwt().encode() + b"\n")


def _setup_minus_diff(repo):
    (repo / ".gitattributes").write_text("*.dat -diff\n")
    repo.git("add", ".gitattributes")
    repo.git("commit", "-q", "-m", "attrs")
    stage_bytes(repo, "attr.dat", (fake_jwt() + "\n").encode())


@pytest.mark.parametrize("setup", [_setup_symlink_to_file, _setup_nul, _setup_minus_diff],
                         ids=["symlink-to-file", "nul-byte", "attr-minus-diff"])
@pytest.mark.parametrize("mode", ["staged", "range"])
def test_diff_text_evasions_are_still_scanned(repo, setup, mode):
    setup(repo)
    if mode == "staged":
        r = run(["--staged"], repo.path)
    else:
        repo.git("commit", "-q", "-m", "evasion")
        r = run(["--range", "HEAD~1..HEAD"], repo.path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert fake_jwt()[:12] not in r.stdout + r.stderr


def test_file_mode_nul_byte_file_is_scanned(tmp_path):
    f = tmp_path / "nul.dat"
    f.write_bytes(b"\0\n" + fake_jwt().encode() + b"\n")
    r = run([str(f)], tmp_path)
    assert r.returncode == 1 and "nul.dat:2" in r.stdout
