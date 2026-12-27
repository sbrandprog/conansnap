from pathlib import Path

from conansnap.capture.build import capture_project
from conansnap.conan.home import conan_home_session
from conansnap.config.loader import LoadedConfig
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.output import output_session
from conansnap.platforms.base import PlatformAdapter


def run_export(loaded: LoadedConfig, layout: ExportLayout, platform: PlatformAdapter) -> Path:
    with output_session(loaded, layout, platform):
        with conan_home_session(loaded, layout, platform) as home:
            capture_project(loaded, layout, platform, home)
    raise ExportError("Snapshot generation is not implemented yet")
