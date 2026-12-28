import argparse
import os
import sys
from collections.abc import Sequence
from importlib import metadata
from pathlib import Path

from conansnap.config.loader import load_config
from conansnap.errors import ConansnapError
from conansnap.layout import ExportLayout
from conansnap.platforms.current import current_platform
from conansnap.signals import export_signal_handlers
from conansnap.workflow import run_export


def get_version() -> str:
    return metadata.version("conansnap")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="conansnap", allow_abbrev=False)
    parser.add_argument("--config", metavar="CONFIG")
    parser.add_argument("--version", action="version", version=f"%(prog)s {get_version()}")
    return parser


def select_config_path(config_value: str | None, cwd: Path | None = None) -> Path:
    current_directory = Path.cwd() if cwd is None else cwd
    path = Path(config_value) if config_value is not None else Path("conansnap.yaml")
    if not path.is_absolute():
        path = current_directory / path
    return Path(os.path.abspath(path))


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)

    try:
        config_path = select_config_path(args.config)
        loaded = load_config(config_path)
        platform = current_platform()
        layout = ExportLayout.create(loaded, platform=platform)
        snapshot_path = run_export(loaded, layout, platform)
    except ConansnapError as exc:
        print(f"conansnap: error: {exc}", file=sys.stderr)
        return exc.exit_code
    except Exception as exc:
        print(f"conansnap: error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(snapshot_path)
    return 0


def entrypoint() -> None:
    with export_signal_handlers():
        raise SystemExit(main())
