"""測試輸出的 secret 遮蔽：headers 的 repr 遮蔽（源頭）＋失敗報告的安全網。

不 import psycopg／dotenv，讓 conftest 與不連 DB 的測試都能載入。regex 與掃描器共用 scripts/secret_patterns.py。
"""
import sys
from pathlib import Path

import pytest

_SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

from secret_patterns import scrub  # noqa: E402


class MaskedHeaders(dict):
    """行為與 dict 完全相同（requests 照常使用），但 repr 把 Bearer token 顯示成 Bearer ***。

    pytest 斷言失敗時的 `where` 行會印出傳入函式的參數 repr，沒有遮蔽的話 JWT 會寫進紅燈證據。
    """

    def __repr__(self) -> str:
        return scrub(dict.__repr__(self))

    __str__ = __repr__


def _scrub_repr_entry(entry) -> None:
    if hasattr(entry, "lines"):
        entry.lines = [scrub(line) for line in entry.lines]
    funcargs = getattr(entry, "reprfuncargs", None)
    if funcargs is not None:
        funcargs.args = [(k, scrub(v)) for k, v in funcargs.args]
    locals_ = getattr(entry, "reprlocals", None)
    if locals_ is not None:
        locals_.lines = [scrub(line) for line in locals_.lines]


def scrub_longrepr(longrepr):
    """就地遮蔽結構化的失敗報告；結構不認得、或遮蔽後仍有殘留時，退回「整段轉字串後遮蔽」。"""
    if longrepr is None or isinstance(longrepr, (tuple, list)):  # skip 的 longrepr 是 tuple
        return longrepr
    if isinstance(longrepr, str):
        return scrub(longrepr)
    try:
        for tb, crash, _descr in longrepr.chain:
            if crash is not None:
                crash.message = scrub(crash.message)
            for entry in getattr(tb, "reprentries", []):
                _scrub_repr_entry(entry)
        longrepr.sections = [(name, scrub(content), *rest) for name, content, *rest in longrepr.sections]
        text = str(longrepr)
        if scrub(text) == text:
            return longrepr
    except Exception:  # noqa: BLE001 - 安全網本身不能讓測試報告壞掉，退回字串
        pass
    return scrub(str(longrepr))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    # sections（Captured stdout 等）不論成敗都遮蔽：-rA／-rP 會印出通過測試的 stdout
    report.sections = [(title, scrub(content)) for title, content in report.sections]
    if report.failed:
        report.longrepr = scrub_longrepr(report.longrepr)
