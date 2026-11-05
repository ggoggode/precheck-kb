"""더미 전용 테스트: fixture 값·고정값에 의존한다. KB_MODE가 dummy가 아니면 건너뛴다.

실제 구현으로 교체할 때 이 디렉터리는 삭제하거나 해당 구현의 fixture 테스트로 바꾼다.
"""
import os

import pytest


def pytest_collection_modifyitems(config, items):
    skip = os.environ.get("KB_MODE", "dummy") != "dummy"
    for item in items:
        if "/tests/dummy/" in str(item.fspath):
            item.add_marker(pytest.mark.dummy)
            if skip:
                item.add_marker(pytest.mark.skip(reason="dummy-only test (KB_MODE != dummy)"))
