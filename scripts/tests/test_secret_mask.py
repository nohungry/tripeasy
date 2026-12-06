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
    env = {**os.environ, "FAKE_TOKEN": fake_jwt(), "HEADERS_KIND": kind}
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
    assert "Bearer ***" in out or "***" in out


def test_masked_headers_alone_hides_token_without_hook(tmp_path):
    """源頭遮蔽單獨有效：不載入安全網 hook 也不洩漏。"""
    rc, out = run_inner(tmp_path, "masked", ["-vv"], conftest=CONFTEST_NO_HOOK)
    check_failed_but_clean(rc, out)


def test_control_plain_dict_without_hook_does_leak(tmp_path):
    """對照組：普通 dict、沒有安全網時確實會洩漏，證明上面的檢查有鑑別力（不是子行程提早死掉）。"""
    rc, out = run_inner(tmp_path, "plain", ["--tb=short"], conftest=CONFTEST_NO_HOOK)
    assert rc == 1 and "1 failed" in out
    assert out.count(MARK) > 0


def test_masked_headers_still_a_working_dict():
    sys.path.insert(0, str(ROOT / "tests"))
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
    env = {**os.environ, "FAKE_TOKEN": fake_jwt()}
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
    sys.path.insert(0, str(ROOT / "tests"))
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "login_token", lambda user: fake_jwt())
    h = module.auth_header({"user_id": "u", "role": "user"})
    assert type(h).__name__ == "MaskedHeaders" and isinstance(h, dict)
    assert h["Authorization"] == "Bearer " + fake_jwt()
    assert MARK not in repr(h) and repr(h) == "{'Authorization': 'Bearer ***'}"
    assert callable(module.pytest_runtest_makereport)
