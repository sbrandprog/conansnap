from pathlib import Path

from conansnap.capture.build import capture_project
from conansnap.conan.home import conan_home_session
from conansnap.config.loader import LoadedConfig
from conansnap.layout import ExportLayout
from conansnap.output import output_session
from conansnap.platforms.base import PlatformAdapter
from conansnap.replay.planner import build_replay_plan
from conansnap.snapshot.writer import write_snapshot
from conansnap.verify.acceptance import verify_snapshot


def run_export(loaded: LoadedConfig, layout: ExportLayout, platform: PlatformAdapter) -> Path:
    with output_session(loaded, layout, platform) as output:
        with conan_home_session(loaded, layout, platform) as home:
            capture = capture_project(loaded, layout, platform, home)
        plan = build_replay_plan(loaded, capture, layout, platform)
        write_snapshot(plan, output)
        verify_snapshot(layout, platform, output)
        return output
