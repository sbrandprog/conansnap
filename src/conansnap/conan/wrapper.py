import argparse
import sys
import traceback
from collections.abc import Sequence
from pathlib import Path

from packaging.version import InvalidVersion, Version

from conansnap.capture.staging import CaptureStaging
from conansnap.diagnostics.actions import (
    NULL_ACTION_LOG,
    activate_action_log,
)
from conansnap.diagnostics.debug import open_child_action_log
from conansnap.errors import ConansnapError, ExportError
from conansnap.tracing.preload import install_preload
from conansnap.tracing.recorder import TraceRecorder
from conansnap.tracing.state import TraceState, clear_tracing, configure_tracing


def validate_runtime() -> None:
    if (sys.version_info.major, sys.version_info.minor) != (3, 12):
        raise ExportError("Conansnap requires Python 3.12")
    try:
        from conan import __version__
    except ImportError as exc:
        raise ExportError(
            "Conan is not available in the exporter Python environment; "
            "standalone Conan executables are not supported"
        ) from exc
    try:
        version = Version(__version__)
    except InvalidVersion as exc:
        raise ExportError(f"Unsupported Conan version {__version__!r}") from exc
    if version < Version("2.33.0") or version >= Version("3.0.0"):
        raise ExportError(f"Unsupported Conan version {version}; expected >=2.33.0,<3.0.0")


def run_conan(
    arguments: list[str],
    trace_path: Path | None = None,
    staging_root: Path | None = None,
    main_project_root: Path | None = None,
) -> int:
    child_log = (
        open_child_action_log(staging_root)
        if staging_root is not None
        else NULL_ACTION_LOG
    )
    with activate_action_log(child_log):
        try:
            return _run_conan_inner(arguments, trace_path, staging_root, main_project_root)
        except BaseException as exc:
            child_log.log_exception(exc)
            raise
        finally:
            child_log.close()


def _run_conan_inner(
    arguments: list[str],
    trace_path: Path | None,
    staging_root: Path | None,
    main_project_root: Path | None,
) -> int:
    validate_runtime()
    capture: CaptureStaging | None
    recorder: TraceRecorder | None
    if staging_root is not None:
        if trace_path is not None:
            raise ExportError("Trace path and staging root are mutually exclusive")
        capture = CaptureStaging(staging_root)
        recorder = capture.recorder
    elif trace_path is not None:
        if main_project_root is not None:
            raise ExportError("Project root requires staging capture mode")
        capture = None
        recorder = TraceRecorder(trace_path)
    else:
        capture = None
        recorder = None

    if recorder is not None:
        configure_tracing(
            TraceState(
                recorder=recorder,
                capture=capture,
                main_project_root=str(main_project_root) if main_project_root else None,
            )
        )
    try:
        try:
            install_preload()
            from conan.cli.cli import main as conan_main
        except Exception as exc:
            raise ExportError(
                "Failed to initialize Conan through the conansnap Python wrapper; "
                "fallback to hook-only or standalone Conan is not supported"
            ) from exc
        try:
            conan_main(arguments)
        except SystemExit as exc:
            code = exc.code
            if code is None:
                return 0
            return int(code) if isinstance(code, int) else 1
        return 0
    finally:
        clear_tracing()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="conansnap-conan-wrapper")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--trace", type=Path)
    mode.add_argument("--staging", type=Path)
    mode.add_argument("--plain", action="store_true")
    parser.add_argument("--main-project-root", type=Path)
    parser.add_argument("conan_args", nargs=argparse.REMAINDER)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    conan_args = list(args.conan_args)
    if conan_args and conan_args[0] == "--":
        conan_args.pop(0)
    try:
        return run_conan(
            conan_args,
            trace_path=args.trace,
            staging_root=args.staging,
            main_project_root=args.main_project_root,
        )
    except ConansnapError as exc:
        traceback.print_exception(exc, file=sys.stderr)
        return exc.exit_code


def entrypoint() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    entrypoint()
