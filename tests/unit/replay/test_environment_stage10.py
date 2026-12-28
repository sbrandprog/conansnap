import os
from pathlib import Path, PurePosixPath

import pytest

from conansnap.errors import ExportError
from conansnap.model.graph import NodeContext
from conansnap.platforms.unix import UnixPlatform
from conansnap.relocation.roots import RootRegistry
from conansnap.replay.environment import (
    prepare_config_environment,
    replay_environment,
)
from conansnap.replay.external_tools import build_external_tool_exclusions


def make_registry(tmp_path: Path) -> RootRegistry:
    registry = RootRegistry()
    source = tmp_path / "source"
    external = tmp_path / "external"
    source.mkdir(exist_ok=True)
    external.mkdir(exist_ok=True)
    registry.add_snapshot("source", source, PurePosixPath("work/main/source"))
    registry.add_external("external", external)
    registry.add_forbidden("home", tmp_path / "home")
    return registry


def test_prepare_config_environment_relocates_and_validates_paths(
    tmp_path: Path,
) -> None:
    registry = make_registry(tmp_path)
    exclusions = build_external_tool_exclusions(
        [], {}, {}, UnixPlatform()
    )
    source = tmp_path / "source"
    external = tmp_path / "external"

    prepared = prepare_config_environment(
        {
            "CMAKE_PREFIX_PATH": f"{source}/lib:{external}/prefix",
            "PREFIX_VALUE": f"{source}/include",
            "LITERAL": "$HOME/literal",
            "RELATIVE": "relative/path",
        },
        registry,
        exclusions,
    )

    assert prepared["CMAKE_PREFIX_PATH"] == (
        "@@SNAPSHOT_ROOT:source@@/lib:"
        "@@SNAPSHOT_EXTERNAL_ROOT:external@@/prefix"
    )
    assert prepared["PREFIX_VALUE"] == "@@SNAPSHOT_ROOT:source@@/include"
    assert prepared["LITERAL"] == "$HOME/literal"
    assert prepared["RELATIVE"] == "relative/path"

    flags_prepared = prepare_config_environment(
        {
            "CFLAGS": f"-I{source}/include -isystem {external}/include",
            "LDFLAGS": f"-L{external}/lib",
            "FILE_URI": f"file://{source}/file.txt",
            "LITERAL_TEMPLATE": "${HOME}/literal",
            "LITERAL_COMMAND": "$(dirname)/literal",
        },
        registry,
        exclusions,
    )
    assert flags_prepared["CFLAGS"] == (
        "-I@@SNAPSHOT_ROOT:source@@/include -isystem "
        "@@SNAPSHOT_EXTERNAL_ROOT:external@@/include"
    )
    assert flags_prepared["LDFLAGS"] == "-L@@SNAPSHOT_EXTERNAL_ROOT:external@@/lib"
    assert flags_prepared["FILE_URI"] == "file://@@SNAPSHOT_ROOT:source@@/file.txt"
    assert flags_prepared["LITERAL_TEMPLATE"] == "${HOME}/literal"
    assert flags_prepared["LITERAL_COMMAND"] == "$(dirname)/literal"

    with pytest.raises(ExportError, match="outside allowed roots"):
        prepare_config_environment(
            {"VALUE": str(tmp_path / "unknown")}, registry, exclusions
        )
    with pytest.raises(ExportError, match="forbidden"):
        prepare_config_environment(
            {"VALUE": str(tmp_path / "home" / "file")}, registry, exclusions
        )


def test_replay_environment_filters_host_env_and_applies_config_overrides(
    tmp_path: Path,
) -> None:
    registry = make_registry(tmp_path)
    source = tmp_path / "source"
    external = tmp_path / "external"
    platform = UnixPlatform()
    recorded = {
        "CONAN_HOME": "/old/home",
        "PWD": "/old/pwd",
        "HOST_VALUE": "same",
        "CHANGED": "recorded",
        "NEW_VALUE": str(source / "value"),
        "PATH": os.pathsep.join(
            [
                str(source / "bin"),
                str(external / "bin"),
                "/unknown/host/bin",
                "relative/bin",
                "/usr/bin",
            ]
        ),
    }
    host_environment = {"HOST_VALUE": "same", "CHANGED": "host"}
    recorded["EXPLICIT_SAME"] = "same"

    environment = replay_environment(
        recorded,
        registry,
        platform,
        host_environment=host_environment,
        explicit_environment=("EXPLICIT_SAME",),
        config_environment={
            "CHANGED": "configured $LITERAL",
            "EXTRA": "extra",
        },
    )

    assert "CONAN_HOME" not in environment
    assert "PWD" not in environment
    assert "HOST_VALUE" not in environment
    assert environment["EXPLICIT_SAME"] == "same"
    assert environment["CHANGED"] == "configured $LITERAL"
    assert environment["NEW_VALUE"] == "@@SNAPSHOT_ROOT:source@@/value"
    assert environment["EXTRA"] == "extra"
    assert environment["PATH"] == os.pathsep.join(
        [
            "@@SNAPSHOT_ROOT:source@@/bin",
            "@@SNAPSHOT_EXTERNAL_ROOT:external@@/bin",
            "relative/bin",
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
        ]
    )

    with_empty = replay_environment(
        {"PATH": "relative::other"},
        registry,
        platform,
        host_environment={},
    )
    assert with_empty["PATH"] == "relative::other:/usr/local/bin:/usr/bin:/bin"


def test_config_path_override_replaces_path_without_system_addition(
    tmp_path: Path,
) -> None:
    registry = make_registry(tmp_path)
    environment = replay_environment(
        {"PATH": "/usr/bin"},
        registry,
        UnixPlatform(),
        config_environment={"PATH": "/custom/bin"},
    )
    assert environment["PATH"] == "/custom/bin"


def test_excluded_tool_paths_removed_from_path_and_single_env(
    tmp_path: Path,
) -> None:
    registry = make_registry(tmp_path)
    tool_root = tmp_path / "cmake-pkg"
    (tool_root / "bin").mkdir(parents=True)
    executable = tool_root / "bin" / "cmake"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o755)
    node = NodeContext(
        "cmake/1.0#rev",
        "pid",
        "build",
        str(tmp_path),
        str(tmp_path),
        str(tmp_path),
        str(tmp_path),
        str(tool_root),
    )
    exclusions = build_external_tool_exclusions(
        [], {"cmake": node}, {}, UnixPlatform()
    )

    environment = replay_environment(
        {
            "PATH": os.pathsep.join([str(tool_root / "bin"), "/usr/bin"]),
            "CMAKE_COMMAND": str(executable),
        },
        registry,
        UnixPlatform(),
        exclusions=exclusions,
    )

    assert str(tool_root) not in environment["PATH"]
    assert environment["PATH"].endswith("/usr/local/bin:/usr/bin:/bin")
    assert environment["CMAKE_COMMAND"] == "@@SNAPSHOT_EXTERNAL_EXECUTABLE:cmake@@"
