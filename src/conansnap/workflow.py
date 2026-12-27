from pathlib import Path

from conansnap.config.loader import LoadedConfig
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout


def run_export(loaded: LoadedConfig, layout: ExportLayout) -> Path:
    raise ExportError("Export workflow is not implemented yet")
