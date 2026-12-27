import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from conansnap.conan.commands import ConanCommandRunner
from conansnap.config.models import ConansnapConfig
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.base import PlatformAdapter


@dataclass(frozen=True)
class ConanInvocation:
    recipe: str
    host_profile: str
    build_profile: str
    host_options: dict[str, str]
    build_options: dict[str, str]
    lockfile: str

    @classmethod
    def from_config(cls, config: ConansnapConfig) -> "ConanInvocation":
        build_profile = config.conan.profiles.build or config.conan.profiles.host
        return cls(
            recipe=config.project.recipe,
            host_profile=config.conan.profiles.host,
            build_profile=build_profile,
            host_options=dict(config.conan.options.host),
            build_options=dict(config.conan.options.build),
            lockfile=config.conan.lockfile,
        )

    def arguments(self) -> list[str]:
        arguments = [
            self.recipe,
            "--profile:host",
            self.host_profile,
            "--profile:build",
            self.build_profile,
            "--lockfile",
            self.lockfile,
            "--build=*",
        ]
        for name, value in self.host_options.items():
            arguments.extend(["-o", f"{name}={value}"])
        for name, value in self.build_options.items():
            arguments.extend(["-o:b", f"{name}={value}"])
        return arguments


@dataclass(frozen=True)
class MetadataPaths:
    graph: Path
    build_order: Path
    lockfile: Path

    @classmethod
    def from_layout(cls, layout: ExportLayout) -> "MetadataPaths":
        root = layout.staging / "metadata"
        return cls(
            graph=root / "graph.json",
            build_order=root / "build-order.json",
            lockfile=root / "conan.lock",
        )


def capture_metadata(
    invocation: ConanInvocation,
    runner: ConanCommandRunner,
    home: Path,
    paths: MetadataPaths,
) -> None:
    paths.graph.parent.mkdir(parents=True, exist_ok=True)
    common = invocation.arguments()
    runner.run(
        [
            "graph",
            "info",
            *common,
            "--format=json",
            "--out-file",
            str(paths.graph),
        ],
        home,
    )
    runner.run(
        [
            "graph",
            "build-order",
            *common,
            "--format=json",
            "--out-file",
            str(paths.build_order),
        ],
        home,
    )


def _consumer_node(graph_path: Path) -> dict[str, Any]:
    try:
        document = json.loads(graph_path.read_text(encoding="utf-8"))
        nodes = document["graph"]["nodes"]
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ExportError(f"Failed to read Conan graph metadata {graph_path}: {exc}") from exc
    for node in nodes.values():
        if node.get("recipe") in {"Consumer", "Editable"}:
            return cast(dict[str, Any], node)
    raise ExportError(f"Conan graph does not contain a main consumer node: {graph_path}")


def verify_main_source_root(
    graph_path: Path,
    configured_source_root: Path,
    platform: PlatformAdapter,
) -> None:
    node = _consumer_node(graph_path)
    source_folder = node.get("source_folder")
    if source_folder is None:
        return
    expected = platform.canonical_path(configured_source_root)
    actual = platform.canonical_path(Path(source_folder))
    if actual != expected:
        raise ExportError(
            f"Main project source root mismatch: configured {expected}, actual {actual}"
        )
