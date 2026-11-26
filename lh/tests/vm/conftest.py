"""vm 테스트 설정. 실제 VM을 쓰는 테스트는 real 표시를 달고 기본으로 건너뛴다."""
from __future__ import annotations

import os

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "real: 실제 VM과 vmrun이 필요한 테스트. LH_VM_REAL=1일 때만 돈다")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("LH_VM_REAL") == "1":
        return
    skip = pytest.mark.skip(reason="실제 VM 테스트. LH_VM_REAL=1로 켠다")
    for item in items:
        if "real" in item.keywords:
            item.add_marker(skip)
