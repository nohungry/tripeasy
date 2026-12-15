"""scripts/init_env.sh：沒有 .env 時以隨機 JWT_SECRET 產生；已有 .env 不動。假值皆在測試內自造。"""
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "init_env.sh"
EXAMPLE_SECRET = "fake/example+secret=value-0123456789"
EXAMPLE = (
    "# 範例設定\n"
    "APP_NAME=demo\n"
    "\n"
    f"JWT_SECRET={EXAMPLE_SECRET}\n"
    "# 資料庫\n"
    "DB_URL=postgresql://u:p@db:5432/x\n"
)


def run(d: Path):
    return subprocess.run(["bash", str(SCRIPT), str(d)], capture_output=True, text=True)


def secret_of(text: str) -> str:
    lines = [l for l in text.split("\n") if l.startswith("JWT_SECRET=")]
    assert len(lines) == 1
    return lines[0].split("=", 1)[1]


@pytest.fixture
def d(tmp_path):
    (tmp_path / ".env.example").write_text(EXAMPLE)
    return tmp_path


def test_creates_env_with_random_secret_only(d):
    r = run(d)
    assert r.returncode == 0, r.stderr
    new = (d / ".env").read_text()
    s = secret_of(new)
    assert re.fullmatch(r"[0-9a-f]{64}", s)
    assert s != EXAMPLE_SECRET
    assert new.replace(s, EXAMPLE_SECRET) == EXAMPLE
    assert sorted(p.name for p in d.iterdir()) == [".env", ".env.example"]


def test_existing_env_untouched(d):
    content = b"FOO=bar\nJWT_SECRET=mine\n"
    (d / ".env").write_bytes(content)
    r = run(d)
    assert r.returncode == 0
    assert (d / ".env").read_bytes() == content
    assert "⚠️" not in r.stderr


def test_second_run_keeps_value(d):
    run(d)
    first = (d / ".env").read_bytes()
    assert run(d).returncode == 0
    assert (d / ".env").read_bytes() == first


def test_existing_env_same_as_example_warns(d):
    content = EXAMPLE.encode()
    (d / ".env").write_bytes(content)
    r = run(d)
    assert r.returncode == 0
    assert "JWT_SECRET" in r.stderr and "⚠️" in r.stderr
    assert (d / ".env").read_bytes() == content


def test_output_never_contains_values(d):
    r = run(d)
    s = secret_of((d / ".env").read_text())
    out = r.stdout + r.stderr
    assert s not in out and EXAMPLE_SECRET not in out
    (d / ".env").write_text(EXAMPLE)
    r = run(d)
    assert EXAMPLE_SECRET not in r.stdout + r.stderr


def assert_clean_failure(d: Path, r):
    assert r.returncode != 0
    assert not (d / ".env").exists()
    assert sorted(p.name for p in d.iterdir()) == [".env.example"]
    assert r.stderr.strip() != ""
    assert EXAMPLE_SECRET not in r.stdout + r.stderr


def test_example_without_jwt_secret_fails_cleanly(tmp_path):
    (tmp_path / ".env.example").write_text("APP_NAME=demo\n")
    r = run(tmp_path)
    assert_clean_failure(tmp_path, r)
    assert ".env.example 必須恰好有一行 JWT_SECRET=" in r.stderr


def test_example_with_two_jwt_secret_lines_fails_cleanly(tmp_path):
    (tmp_path / ".env.example").write_text(EXAMPLE + "JWT_SECRET=another-fake\n")
    r = run(tmp_path)
    assert_clean_failure(tmp_path, r)
    assert "必須恰好有一行" in r.stderr
    assert "another-fake" not in r.stdout + r.stderr


def test_missing_example_fails_cleanly(tmp_path):
    r = run(tmp_path)
    assert r.returncode != 0
    assert not (tmp_path / ".env").exists()
    assert list(tmp_path.iterdir()) == []
    assert "找不到" in r.stderr


@pytest.mark.parametrize(
    "body, msg",
    [
        ("echo abc", "驗證失敗"),
        ("echo " + "Z" * 64, "驗證失敗"),
        ("exit 3", "openssl 產生隨機值失敗"),
    ],
    ids=["too_short", "64_non_hex", "nonzero_exit"],
)
def test_bad_openssl_fails_cleanly(d, tmp_path_factory, body, msg):
    bindir = tmp_path_factory.mktemp("bin")
    fake = bindir / "openssl"
    fake.write_text("#!/bin/sh\n" + body + "\n")
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}"}
    r = subprocess.run(["bash", str(SCRIPT), str(d)], capture_output=True, text=True, env=env)
    assert_clean_failure(d, r)
    assert msg in r.stderr
    assert "ZZZZ" not in r.stdout + r.stderr


@pytest.mark.parametrize(
    "content",
    [b"FOO=bar\n", b"JWT_SECRET=a\nJWT_SECRET=b\nFOO=bar\n"],
    ids=["no_jwt_line", "two_jwt_lines"],
)
def test_existing_env_odd_jwt_lines_untouched_no_warning(d, content):
    (d / ".env").write_bytes(content)
    r = run(d)
    assert r.returncode == 0
    assert (d / ".env").read_bytes() == content
    assert "⚠️" not in r.stderr
    assert sorted(p.name for p in d.iterdir()) == [".env", ".env.example"]


def test_new_env_mode_is_600(d):
    assert run(d).returncode == 0
    assert stat.S_IMODE((d / ".env").stat().st_mode) == 0o600
