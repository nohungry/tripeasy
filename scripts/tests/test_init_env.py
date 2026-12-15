"""scripts/init_env.sh：沒有 .env 時以隨機 JWT_SECRET 產生；已有 .env 不動。假值皆在測試內自造。"""
import re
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


def test_example_without_jwt_secret_fails_cleanly(tmp_path):
    (tmp_path / ".env.example").write_text("APP_NAME=demo\n")
    r = run(tmp_path)
    assert r.returncode != 0
    assert not (tmp_path / ".env").exists()
    assert [p.name for p in tmp_path.iterdir()] == [".env.example"]
