"""Settings shared by every test."""

from __future__ import annotations

import sys

import pytest

from specular.adapters.utils import switches


@pytest.fixture(autouse=True)
def switches_come_from_the_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """An on/off switch exported in the developer's shell, such as ``SPECULAR_SANDBOX``, does not reach the tests."""
    for name in switches.DEFAULTS:
        monkeypatch.delenv(name, raising=False)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Skip a test marked ``linux_only("<what it needs>")`` on other platforms."""
    for item in items:
        marker = item.get_closest_marker("linux_only")
        if marker is None:
            continue
        if len(marker.args) != 1 or not isinstance(marker.args[0], str) or not marker.args[0]:
            raise pytest.UsageError(
                f'{item.nodeid}: linux_only needs one reason, such as linux_only("signals through a pidfd")'
            )
        item.add_marker(pytest.mark.skipif(sys.platform != "linux", reason=f"Linux-only: {marker.args[0]}"))
