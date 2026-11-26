"""memory 테스트 설정. 실제 모델 테스트(real 표시)는 --run-real을 줄 때만 돈다."""
from __future__ import annotations

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--run-real", action="store_true", default=False, help="실제 임베딩 모델 테스트를 돌린다")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "real: 실제 임베딩 모델이 필요한 테스트 (기본은 건너뜀)")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-real"):
        return
    skip = pytest.mark.skip(reason="실제 모델 테스트, --run-real로 돌린다")
    for item in items:
        if "real" in item.keywords:
            item.add_marker(skip)
