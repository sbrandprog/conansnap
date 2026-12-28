import sys

import pytest

from conansnap.errors import ExportError
from conansnap.platforms.current import current_platform
from conansnap.platforms.unix import UnixPlatform


def test_current_platform_supports_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")

    assert isinstance(current_platform(), UnixPlatform)


@pytest.mark.parametrize("name", ["darwin", "win32"])
def test_current_platform_rejects_unsupported_systems(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr(sys, "platform", name)

    with pytest.raises(ExportError, match="Linux is currently required"):
        current_platform()
