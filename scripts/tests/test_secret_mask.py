"""紅燈輸出不得洩漏 JWT：用 subprocess 在暫存目錄跑一個故意失敗的測試，檢查輸出。

暫存目錄的 conftest 只載入 tests/secret_mask.py（不連 DB、不觸發 purge fixture）。
假 token 在執行期產生並以環境變數傳給子行程，原始碼與暫存測試檔都不含 token 字面值。
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MARK = "ey" + "J"


def clean_env(**extra) -> dict:
    """子行程的環境：只帶必要的變數，不繼承父行程（可能已被 load_dotenv 灌入 .env 的值）。"""
    base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT") if k in os.environ}
    return {**base, **extra}


def fake_jwt() -> str:
    return MARK + "hbGciOiJIUzI1NiJ9" + "." + "a1b2c3d4e5f6g7h8i9j0k1l2" + "." + "m3n4o5p6q7r8s9t0u1v2w3x4"


CONFTEST = f"""
import os, sys
sys.path[:0] = [{str(ROOT / "tests")!r}, {str(ROOT / "scripts")!r}]
from secret_mask import MaskedHeaders, pytest_runtest_makereport  # noqa: F401  (安全網 hook)
"""

CONFTEST_NO_HOOK = f"""
import sys
sys.path[:0] = [{str(ROOT / "tests")!r}, {str(ROOT / "scripts")!r}]
from secret_mask import MaskedHeaders  # noqa: F401
"""

# 與 tests/test_admin_products.py 相同的呼叫形式：assert _patch(api, h, ...).status_code == 200
TEST_BODY = """
import os
from conftest import MaskedHeaders


class FakeResponse:
    status_code = 401


class Api:
    pass


def _patch(api, headers, path, body):
    return FakeResponse()


def _headers():
    token = os.environ["FAKE_TOKEN"]
    if os.environ["HEADERS_KIND"] == "masked":
        return MaskedHeaders({"Authorization": f"Bearer {token}"})
    return {"Authorization": f"Bearer {token}"}


def test_patch_fails():
    api, h = Api(), _headers()
    assert _patch(api, h, "/api/v1/admin/products/x", {"name": "n"}).status_code == 200
"""


def run_inner(tmp_path, kind, args, conftest=CONFTEST):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "conftest.py").write_text(conftest)
    (tmp_path / "test_inner.py").write_text(textwrap.dedent(TEST_BODY))
    env = clean_env(FAKE_TOKEN=fake_jwt(), HEADERS_KIND=kind)
    proc = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args, "test_inner.py"],
                          cwd=tmp_path, env=env, capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


def check_failed_but_clean(rc, out):
    # 先取計數再斷言，失敗時 pytest 不會把含 token 的整段輸出印出來
    leaks = out.count(MARK)
    assert rc == 1 and "1 failed" in out, "子行程應該是『斷言失敗』，不是匯入錯誤"
    assert "assert 401 == 200" in out
    assert leaks == 0, f"輸出含 {leaks} 個 JWT"


@pytest.mark.parametrize("args", [["--tb=short"], ["-vv"], ["--tb=long"], ["-vv", "--tb=long", "-l"]])
@pytest.mark.parametrize("kind", ["masked", "plain"])
def test_failure_output_has_no_jwt(tmp_path, kind, args):
    rc, out = run_inner(tmp_path, kind, args)
    check_failed_but_clean(rc, out)
    assert "Bearer ***" in out  # 兩種 headers 在報告裡都是 Bearer ***，不是別的遮蔽形式


def test_masked_headers_alone_hides_token_without_hook(tmp_path):
    """源頭遮蔽單獨有效：不載入安全網 hook 也不洩漏。"""
    rc, out = run_inner(tmp_path, "masked", ["-vv"], conftest=CONFTEST_NO_HOOK)
    check_failed_but_clean(rc, out)


def test_control_plain_dict_without_hook_does_leak(tmp_path):
    """對照組：普通 dict、沒有安全網時確實會洩漏，證明上面的檢查有鑑別力（不是子行程提早死掉）。"""
    rc, out = run_inner(tmp_path, "plain", ["--tb=short"], conftest=CONFTEST_NO_HOOK)
    assert rc == 1 and "1 failed" in out
    assert out.count(MARK) > 0


def test_masked_headers_still_a_working_dict(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    from secret_mask import MaskedHeaders

    h = MaskedHeaders({"Authorization": "Bearer " + fake_jwt()})
    assert h["Authorization"].startswith("Bearer ey")
    assert isinstance(h, dict) and {**h, "X": "1"}["X"] == "1"
    assert MARK not in repr(h) and MARK not in str(h) and "Bearer ***" in repr(h)

    import requests

    req = requests.Request("GET", "http://localhost/x", headers=h).prepare()
    assert req.headers["Authorization"] == h["Authorization"]  # 實際送出的值不受影響


def test_captured_output_and_longrepr_sections_scrubbed(tmp_path):
    """測試自己 print 出 token（Captured stdout 區段）也要被遮蔽，報告不能因 sections 結構而退回未遮蔽。"""
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "conftest.py").write_text(CONFTEST)
    (tmp_path / "test_inner.py").write_text(
        "import os\n\n\ndef test_prints_token():\n    print('debug', os.environ['FAKE_TOKEN'])\n    assert False\n"
    )
    env = clean_env(FAKE_TOKEN=fake_jwt())
    proc = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "test_inner.py"],
                          cwd=tmp_path, env=env, capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    leaks = out.count(MARK)
    assert proc.returncode == 1 and "1 failed" in out and "Captured stdout call" in out
    assert leaks == 0


def test_real_auth_header_returns_masked_headers(monkeypatch):
    """tests/conftest.py 的 auth_header() 接線：用 importlib 載入（同 e2e/conftest.py），login_token 換成假的。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("tests_conftest_probe", ROOT / "tests" / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    import dotenv

    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)  # 不要把真實 .env 灌進 os.environ
    monkeypatch.delenv("JWT_SECRET", raising=False)
    spec.loader.exec_module(module)
    assert "JWT_SECRET" not in os.environ
    monkeypatch.setattr(module, "login_token", lambda user: fake_jwt())
    h = module.auth_header({"user_id": "u", "role": "user"})
    assert type(h).__name__ == "MaskedHeaders" and isinstance(h, dict)
    assert h["Authorization"] == "Bearer " + fake_jwt()
    assert MARK not in repr(h) and repr(h) == "{'Authorization': 'Bearer ***'}"
    assert callable(module.pytest_runtest_makereport)


# ---- 通過的測試也不能洩漏（-rA／-rP 會印出通過測試的 Captured stdout） ----

@pytest.mark.parametrize("flag", ["-rA", "-rP"])
def test_passing_test_captured_output_scrubbed_with_report_flags(tmp_path, flag):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "conftest.py").write_text(CONFTEST)
    (tmp_path / "test_inner.py").write_text(
        "import os\n\n\ndef test_prints_token():\n    print('debug', os.environ['FAKE_TOKEN'])\n"
    )
    proc = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", flag, "test_inner.py"],
                          cwd=tmp_path, env=clean_env(FAKE_TOKEN=fake_jwt()), capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    leaks = out.count(MARK)
    assert proc.returncode == 0 and "1 passed" in out and "Captured stdout call" in out
    assert leaks == 0


# ---- saferepr 截斷成「頭...尾」的 JWT：尾段也要遮掉 ----

LONG_BODY = "".join(chr(65 + (i * 7) % 26) + chr(97 + (i * 11) % 26) + str(i % 10) for i in range(150))  # 450 字元


def long_jwt() -> str:
    return MARK + "hbGciOiJIUzI1NiJ9" + "." + LONG_BODY + "." + "sig" + LONG_BODY[:40]


TRUNC_TEST_BODY = """
import os


def f(d):
    return 401


def test_truncated_repr():
    T = os.environ["FAKE_TOKEN"]
    assert f({"token": T}) == 200
"""


@pytest.mark.parametrize("args", [[], ["--tb=short"]])
def test_truncated_jwt_tail_is_scrubbed(tmp_path, args):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "conftest.py").write_text(CONFTEST)
    (tmp_path / "test_inner.py").write_text(TRUNC_TEST_BODY)
    token = long_jwt()
    proc = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args, "test_inner.py"],
                          cwd=tmp_path, env=clean_env(FAKE_TOKEN=token), capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 1 and "assert 401 == 200" in out
    windows = {token[k:k + 12] for k in range(len(token) - 12)}
    leaked = sum(1 for w in windows if w in out)  # 只計數，不印出內容
    assert leaked == 0, f"輸出殘留 {leaked} 個 token 片段"


# ---- 截斷後頭段不足 20 字元或完全消失：只剩「頭...尾」的尾段，也不能外洩 ----

def pad_jwt() -> str:
    """236 字元的假 token（與 saferepr 截斷的邊界案例相同長度）。"""
    head, sig = MARK + "hbGciOiJIUzI1NiJ9", "sig" + LONG_BODY[:40]
    body = LONG_BODY[: 236 - len(head) - len(sig) - 2]
    token = head + "." + body + "." + sig
    assert len(token) == 236
    return token


TAIL_CASES = {
    "list": 'assert f(["p" * PAD, T, T]) == 200',
    "dict": 'assert f({"token": T, "pad": "p" * PAD}) == 200',
}


@pytest.mark.parametrize("args", [[], ["--tb=short"], ["-l"]])
@pytest.mark.parametrize("pad", [0, 60, 104, 150])
@pytest.mark.parametrize("case", sorted(TAIL_CASES))
def test_truncated_tail_without_full_head_is_scrubbed(tmp_path, case, pad, args):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "conftest.py").write_text(CONFTEST)
    stmt = TAIL_CASES[case].replace("PAD", str(pad))
    (tmp_path / "test_inner.py").write_text(
        f"import os\n\n\ndef f(x):\n    return 401\n\n\ndef test_it():\n    T = os.environ['FAKE_TOKEN']\n    {stmt}\n")
    token = pad_jwt()
    proc = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args, "test_inner.py"],
                          cwd=tmp_path, env=clean_env(FAKE_TOKEN=token), capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 1 and "assert 401 == 200" in out
    windows = {token[k:k + 12] for k in range(len(token) - 12)}
    leaked = sum(1 for w in windows if w in out)  # 只計數，不印出內容
    assert leaked == 0, f"輸出殘留 {leaked} 個 token 片段"


@pytest.mark.parametrize("text", [
    "foo...bar.py",
    "1.2.3...4.5",
    "*** tests/x.py:12",
    "see ***.py",
    "Wait for it... and then continue.",
    "loading... done. Next: step.two.three",
    "tests/test_a.py::test_x...FAILED",
    "version 1.2.3...1.2.4",
    "assert [1, 2, 3, ...] == []",
    "see docs.example.com...more.info.here",
    "ey" + "J...",  # 沒有尾段的孤立 eyJ（不構成 token）
])
def test_scrub_keeps_ordinary_text(text):
    import secret_patterns as sp

    assert sp.scrub(text) == text


@pytest.mark.parametrize("text", [
    "...tests.unit.test_Module2.TestCase.test_method_name",
    "v1.2.3...Release-2026.12.07-candidate",
])
def test_scrub_known_false_positives_are_masked(text):
    """已知會被誤遮的形狀（省略號後接 24 字元以上、含數字與大寫字母的長串）：把現狀釘住，改規則時要有意識地改這裡。"""
    import secret_patterns as sp

    assert sp.scrub(text) != text
    assert "***" in sp.scrub(text)


def test_scrub_masks_ellipsis_tail_and_short_head():
    import secret_patterns as sp

    tail = "A1b2C3d4E5f6G7h8I9j0" + "." + "K1l2M3n4O5p6Q7r8S9t0" + "." + "sigABCDEFGH12345"
    assert sp.scrub(f"'xx...{tail}'") == "'xx***'"
    assert sp.scrub(f"'{MARK}hbGci...{tail}'") == "'***'"
    assert sp.scrub(f"{{'token': ...{tail}}}") == "{'token': ***}"


def test_scrub_short_head_swallows_short_tail():
    """短 eyJ 頭段後接省略號與不足 24 字元的尾段：整段遮成 ***，尾段不得殘留。"""
    import secret_patterns as sp

    short_tail = "a1B2c3D4e5F6g7"
    assert sp.scrub(f"'{MARK}hbGci...{short_tail}'") == "'***'"
