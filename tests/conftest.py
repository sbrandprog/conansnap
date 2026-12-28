from pathlib import Path, PurePosixPath
from typing import Any

import pytest
import yaml

from conansnap.model.graph import NodeContext
from conansnap.model.replay import (
    ArtifactPlan,
    ReplayCommand,
    ReplayGeneratedFile,
    ReplayNode,
    ReplayPhase,
    ReplayPlan,
    ReplayPreparation,
    SnapshotRootMapping,
)


@pytest.fixture
def config_data() -> dict[str, Any]:
    return {
        "version": 1,
        "project": {"recipe": "./conanfile.py"},
        "output": "./snapshot",
        "conan": {
            "lockfile": "./conan.lock",
            "profiles": {"host": "default", "build": None},
        },
        "conan_home": {"config_install": [{"source": "./conan-config", "type": "dir"}]},
        "artifacts": {"globs": ["*.tar.gz", "*.zip"]},
    }


@pytest.fixture
def export_data(config_data: dict[str, Any]) -> dict[str, Any]:
    config_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    config_data["output"] = "./output/snapshot"
    return config_data


@pytest.fixture
def make_config_file(tmp_path: Path):
    def make(data: Any, name: str = "conansnap.yaml") -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return path

    return make


@pytest.fixture
def replay_plan_factory():
    def make(
        root: Path,
        commands: tuple[ReplayCommand, ...] | None = None,
        artifact_globs: tuple[str, ...] = ("*.tar.gz",),
        artifact_roots: tuple[str, ...] = ("@@SNAPSHOT_ROOT:main-build@@",),
        system_path: str = "/usr/local/bin:/usr/bin:/bin",
    ) -> ReplayPlan:
        capture_root = root / "capture"
        frozen_source = capture_root / "sources" / "main"
        generated_source = capture_root / "replay" / "generated" / "main"
        frozen_source.mkdir(parents=True)
        generated_source.mkdir(parents=True)
        (frozen_source / "source.txt").write_text("frozen\n", encoding="utf-8")
        (generated_source / "toolchain.cmake").write_text(
            'set(BUILD_ROOT "@@SNAPSHOT_ROOT:main-build@@")\n', encoding="utf-8"
        )
        node = NodeContext(
            reference="main/1.0",
            package_id=None,
            context="host",
            recipe_folder=str(root / "original"),
            source_folder=str(root / "original"),
            build_folder=str(root / "original-build"),
            generators_folder=str(root / "original-generators"),
            package_folder=str(root / "original-package"),
            consumer=True,
        )
        mappings = (
            SnapshotRootMapping(
                "main-source", root / "original", PurePosixPath("work/main/source")
            ),
            SnapshotRootMapping(
                "main-build", root / "original-build", PurePosixPath("work/main/build")
            ),
            SnapshotRootMapping(
                "main-generators",
                root / "original-generators",
                PurePosixPath("work/main/generators"),
            ),
            SnapshotRootMapping(
                "main-package", root / "original-package", PurePosixPath("work/main/package")
            ),
            SnapshotRootMapping(
                "out-install", root / "output-install", PurePosixPath("out/install")
            ),
            SnapshotRootMapping(
                "out-artifact", root / "output-artifact", PurePosixPath("out/artifact")
            ),
        )
        if commands is None:
            commands = (
                ReplayCommand(
                    original_operation_id="op-artifact",
                    command='printf package > "@@SNAPSHOT_ROOT:main-build@@/demo.tar.gz"',
                    cwd="@@SNAPSHOT_ROOT:main-build@@",
                    environment={"PATH": "/usr/bin:/bin"},
                    shell=True,
                    scope="build",
                    ignore_errors=False,
                    quiet=False,
                    return_code=0,
                ),
            )
        return ReplayPlan(
            derived_root=capture_root / "replay",
            snapshot_roots=mappings,
            external_roots=(),
            nodes={
                "main": ReplayNode(
                    node=node,
                    frozen_source=frozen_source,
                    generated_source=generated_source,
                    generated_text_files=(
                        ReplayGeneratedFile(PurePosixPath("toolchain.cmake"), "cmake"),
                    ),
                    root_ids={
                        "source": "main-source",
                        "build": "main-build",
                        "generators": "main-generators",
                        "package": "main-package",
                    },
                )
            },
            preparations=(ReplayPreparation("main", "main-source", "main-generators"),),
            phases=(ReplayPhase("main", "build", commands),),
            system_path=system_path,
            artifacts=ArtifactPlan(artifact_globs, artifact_roots),
        )

    return make
