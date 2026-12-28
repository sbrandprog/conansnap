import time
from pathlib import Path

from conansnap.capture.build import capture_project
from conansnap.conan.home import conan_home_session
from conansnap.config.loader import LoadedConfig
from conansnap.diagnostics.debug import open_debug_session
from conansnap.layout import ExportLayout
from conansnap.output import output_session
from conansnap.platforms.base import PlatformAdapter
from conansnap.preflight import validate_debug_paths
from conansnap.replay.planner import build_replay_plan
from conansnap.snapshot.writer import write_snapshot
from conansnap.verify.acceptance import verify_snapshot


def run_export(loaded: LoadedConfig, layout: ExportLayout, platform: PlatformAdapter) -> Path:
    if layout.debug_root is not None:
        validate_debug_paths(loaded, layout, platform)
    with open_debug_session(loaded, layout, platform) as debug:
        started = time.perf_counter()
        try:
            debug.log_started(loaded, layout, platform)
        except Exception:
            pass
        try:
            with output_session(loaded, layout, platform) as output:
                with conan_home_session(loaded, layout, platform) as home:
                    capture = capture_project(loaded, layout, platform, home)
                    plan = build_replay_plan(loaded, capture, layout, platform)
                    write_snapshot(plan, output)
                    verify_snapshot(layout, platform, output)
                    result = output
        except BaseException as exc:
            debug.log_exception(exc)
            try:
                debug.log_finished(False, time.perf_counter() - started)
            except Exception:
                pass
            raise
        debug.log_finished(True, time.perf_counter() - started)
        return result
