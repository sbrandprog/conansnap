import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from packaging.version import Version

from conansnap.errors import ConansnapError, ExportError
from conansnap.tracing.preload import install_preload
from conansnap.tracing.recorder import TraceRecorder
from conansnap.tracing.state import TraceState, clear_tracing, configure_tracing


def validate_runtime() -> None:
    if sys.version_info.major == 3 and sys.version_info.minor < 12:
        raise ExportError("Conansnap requires Python >= 3.12")
    from conan import __version__

    version = Version(__version__)
    if version < Version("2.33.0") or version >= Version("3.0.0"):
        raise ExportError(f"Unsupported Conan version {version}; expected >=2.33.0,<3.0.0")


def run_conan(arguments: list[str], trace_path: Path) -> int:
    validate_runtime()
    recorder = TraceRecorder(trace_path)
    configure_tracing(TraceState(recorder=recorder))
    try:
        install_preload()
        from conan.cli.cli import main as conan_main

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
    parser.add_argument("--trace", required=True, type=Path)
    parser.add_argument("conan_args", nargs=argparse.REMAINDER)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    conan_args = list(args.conan_args)
    if conan_args and conan_args[0] == "--":
        conan_args.pop(0)
    try:
        return run_conan(conan_args, args.trace)
    except ConansnapError as exc:
        print(f"conansnap wrapper: error: {exc}", file=sys.stderr)
        return exc.exit_code


def entrypoint() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    entrypoint()
