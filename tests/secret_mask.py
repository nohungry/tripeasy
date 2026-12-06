"""（TDD 紅燈用的空殼：尚未遮蔽）"""
import pytest


class MaskedHeaders(dict):
    pass


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    yield
