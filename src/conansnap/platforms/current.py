import sys

from conansnap.errors import ExportError
from conansnap.platforms.base import PlatformAdapter
from conansnap.platforms.unix import UnixPlatform


def current_platform() -> PlatformAdapter:
    if sys.platform.startswith("linux"):
        return UnixPlatform()
    raise ExportError(f"Unsupported platform: {sys.platform}; Linux is currently required")
