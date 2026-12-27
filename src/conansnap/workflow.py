from pathlib import Path

from conansnap.config.loader import LoadedConfig
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.base import PlatformAdapter


def run_export(loaded: LoadedConfig, layout: ExportLayout, platform: PlatformAdapter) -> Path:
    raise ExportError("Export workflow is not implemented yet")
