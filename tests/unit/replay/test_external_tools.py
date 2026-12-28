import json
import os
from pathlib import Path

import pytest

from conansnap.errors import ExportError
from conansnap.model.file_ops import FileOperation
from conansnap.model.graph import NodeContext
from conansnap.platforms.unix import UnixPlatform
from conansnap.replay.external_tools import (
    ExternalToolExclusions,
    build_external_tool_exclusions,
)


def make_node(
    tmp_path: Path,
    name: str,
    context: str = "build",
    package_folder: Path | None = None,
) -> NodeContext:
    root = package_folder if package_folder is not None else tmp_path / f"{name}-pkg"
    return NodeContext(
        reference=f"{name}/1.0#rev",
        package_id="pid",
        context=context,
        recipe_folder=str(tmp_path),
        source_folder=str(tmp_path),
        build_folder=str(tmp_path),
        generators_folder=str(tmp_path),
        package_folder=str(root),
    )


def make_exclusions(tmp_path: Path, names: list[str] | None = None) -> tuple[ExternalToolExclusions, Path, Path]:
    cmake_pkg = tmp_path / "cmake-pkg"
    (cmake_pkg / "bin").mkdir(parents=True)
    cmake = cmake_pkg / "bin" / "cmake"
    cmake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    cmake.chmod(0o755)
    (cmake_pkg / "share").mkdir()
    (cmake_pkg / "share" / "resource.txt").write_text("data", encoding="utf-8")
    ninja_pkg = tmp_path / "ninja-pkg"
    (ninja_pkg / "bin").mkdir(parents=True)
    ninja = ninja_pkg / "bin" / "ninja"
    ninja.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    ninja.chmod(0o755)
    nodes = {
        "cmake": make_node(tmp_path, "cmake", "build", cmake_pkg),
        "ninja": make_node(tmp_path, "ninja", "build", ninja_pkg),
        "host-cmake": make_node(tmp_path, "cmake", "host", tmp_path / "host-cmake-pkg"),
        "custom": make_node(tmp_path, "customtool", "build", tmp_path / "custom-pkg"),
    }
    exclusions = build_external_tool_exclusions(
        names or [],
        nodes,
        {},
        UnixPlatform(),
    )
    return exclusions, cmake_pkg, ninja_pkg


def test_excludes_builtin_and_configured_build_context_only(tmp_path: Path) -> None:
    exclusions, _, _ = make_exclusions(tmp_path, ["customtool"])

    assert "cmake" in exclusions.excluded_node_ids
    assert "ninja" in exclusions.excluded_node_ids
    assert "custom" in exclusions.excluded_node_ids
    assert "host-cmake" not in exclusions.excluded_node_ids


def test_rewrites_command_executable_and_arguments(tmp_path: Path) -> None:
    exclusions, cmake_pkg, ninja_pkg = make_exclusions(tmp_path)
    cmake = cmake_pkg / "bin" / "cmake"
    ninja = ninja_pkg / "bin" / "ninja"

    rewritten = exclusions.rewrite_command(
        f'"{cmake}" --version -DCMAKE_MAKE_PROGRAM={ninja}',
        shell=True,
        context="test",
    )
    assert '"cmake" --version' in rewritten
    assert (
        "-DCMAKE_MAKE_PROGRAM=@@SNAPSHOT_EXTERNAL_EXECUTABLE:ninja@@"
        in rewritten
    )
    assert str(cmake_pkg) not in rewritten
    assert str(ninja_pkg) not in rewritten

    nonshell = exclusions.rewrite_command(
        str(cmake), shell=False, context="test"
    )
    assert nonshell == "cmake"


def test_rewrites_relative_excluded_executables(tmp_path: Path) -> None:
    exclusions, cmake_pkg, ninja_pkg = make_exclusions(tmp_path)
    workdir = tmp_path / "work"
    cmake = cmake_pkg / "bin" / "cmake"
    ninja = ninja_pkg / "bin" / "ninja"
    relative_cmake = os.path.relpath(cmake, workdir)
    relative_ninja = os.path.relpath(ninja, workdir)

    rewritten = exclusions.rewrite_command(
        f'"{relative_cmake}" -DCMAKE_MAKE_PROGRAM={relative_ninja}',
        shell=True,
        context="relative",
        cwd=str(workdir),
    )
    assert '"cmake"' in rewritten
    assert "-DCMAKE_MAKE_PROGRAM=@@SNAPSHOT_EXTERNAL_EXECUTABLE:ninja@@" in rewritten
    assert exclusions.rewrite_command(
        relative_cmake,
        shell=False,
        context="relative",
        cwd=str(workdir),
    ) == "cmake"


def test_removes_path_list_entries_and_resolves_generated_executables(
    tmp_path: Path,
) -> None:
    exclusions, cmake_pkg, ninja_pkg = make_exclusions(tmp_path)
    path_value = f"/opt/tools:{cmake_pkg}/bin:/usr/bin"
    assert exclusions.remove_from_path_list(path_value) == "/opt/tools:/usr/bin"

    generated = (
        f'export PATH="$PATH":"{cmake_pkg}/bin"\n'
        f'set(TOOL "{ninja_pkg}/bin/ninja")\n'
    )
    rewritten = exclusions.rewrite_generated_text(generated, "shell", "generated.sh")
    assert f"{cmake_pkg}/bin" not in rewritten
    assert f"{ninja_pkg}/bin/ninja" not in rewritten
    assert "@@SNAPSHOT_EXTERNAL_EXECUTABLE:ninja@@" in rewritten


def test_rejects_cwd_resource_root_and_remaining_references(tmp_path: Path) -> None:
    exclusions, cmake_pkg, _ = make_exclusions(tmp_path)
    resource = cmake_pkg / "share" / "resource.txt"

    with pytest.raises(ExportError, match="not allowed in cwd"):
        exclusions.check_cwd(str(cmake_pkg / "bin"), "cwd")
    with pytest.raises(ExportError, match="Non-executable excluded package"):
        exclusions.rewrite_command(
            f"tool {resource}", shell=True, context="command"
        )
    with pytest.raises(ExportError, match="Non-executable excluded package"):
        exclusions.rewrite_command(
            f"tool {cmake_pkg}", shell=True, context="command"
        )
    with pytest.raises(ExportError, match="Excluded package path remains"):
        exclusions.ensure_clean_text(
            f"leftover {cmake_pkg}/bin/cmake", "leftover"
        )


def test_flags_trailing_slashes_lists_and_crlf_handling(tmp_path: Path) -> None:
    exclusions, cmake_pkg, ninja_pkg = make_exclusions(tmp_path)
    cmake = cmake_pkg / "bin" / "cmake"

    with pytest.raises(ExportError, match="Non-executable excluded package reference"):
        exclusions.rewrite_command(
            f"gcc -isystem{cmake_pkg}/share",
            shell=True,
            context="flags",
            cwd=str(tmp_path),
        )
    flagged = exclusions.rewrite_command(
        f"gcc -I{cmake} --version",
        shell=True,
        context="flags",
    )
    assert "-I@@SNAPSHOT_EXTERNAL_EXECUTABLE:cmake@@" in flagged
    assert exclusions.rewrite_command(
        f"gcc @{cmake} --version",
        shell=True,
        context="flags",
    ).endswith("@@SNAPSHOT_EXTERNAL_EXECUTABLE:cmake@@ --version")

    generated_shell = (
        f'export PATH="{cmake_pkg}/bin/:/usr/bin"\r\n'
        f'export CMAKE_PREFIX_PATH="/opt;{cmake_pkg}"\r\n'
    )
    rewritten_shell = exclusions.rewrite_generated_text(
        generated_shell, "shell", "generated.sh"
    )
    assert "\r\n" in rewritten_shell
    assert f"{cmake_pkg}/bin" not in rewritten_shell
    assert f"{cmake_pkg}" not in rewritten_shell
    assert "/:/" not in rewritten_shell
    assert "CMAKE_PREFIX_PATH=\"/opt\"" in rewritten_shell

    cmake_generated = f'set(CMAKE_PREFIX_PATH "/opt;{cmake_pkg}/share")\n'
    rewritten_cmake = exclusions.rewrite_generated_text(
        cmake_generated, "cmake", "generated.cmake"
    )
    assert rewritten_cmake == 'set(CMAKE_PREFIX_PATH "/opt")\n'

    json_generated = f'["/opt", "{cmake_pkg}/share"]\n'
    rewritten_json = exclusions.rewrite_generated_text(
        json_generated, "json", "generated.json"
    )
    assert str(cmake_pkg) not in rewritten_json

    presets = (
        '{"configurePresets": [{"environment": '
        f'{{"PATH": "{cmake_pkg}/bin:/usr/bin", "UNCHANGED": "value"}}}}]}}\n'
    )
    rewritten_presets = exclusions.rewrite_generated_text(
        presets, "json", "CMakePresets.json"
    )
    environment = json.loads(rewritten_presets)["configurePresets"][0]["environment"]
    assert environment == {"PATH": "/usr/bin", "UNCHANGED": "value"}
    assert '"UNCHANGED": "value"' in rewritten_presets

    multiline = f"echo hi\n\"{cmake}\" --version\nenv X=1 {cmake} --version\n"
    rewritten_multiline = exclusions.rewrite_command(
        multiline, shell=True, context="multiline"
    )
    assert f"{cmake}" not in rewritten_multiline
    assert '"cmake" --version' in rewritten_multiline
    assert "env X=1 cmake --version" in rewritten_multiline


def test_rejects_quoted_non_executable_paths_outside_path_lists(
    tmp_path: Path,
) -> None:
    exclusions, cmake_pkg, _ = make_exclusions(tmp_path)
    resource = cmake_pkg / "share"
    with pytest.raises(ExportError, match="Non-executable excluded package"):
        exclusions.rewrite_generated_text(
            f'{{"path": "{resource}"}}', "json", "object.json"
        )
    with pytest.raises(ExportError, match="Non-executable excluded package"):
        exclusions.rewrite_generated_text(
            f'set(FOO "{resource}")', "cmake", "script.cmake"
        )
    with pytest.raises(ExportError, match="Non-executable excluded package"):
        exclusions.rewrite_environment_value("FOO", f'"{resource}"', "env")
    with pytest.raises(ExportError, match="Non-executable excluded package"):
        exclusions.rewrite_generated_text(
            f'export FOO="{resource}"', "shell", "script.sh"
        )


@pytest.mark.parametrize(
    "prefix",
    [b"\x00", b"\xff"],
)
def test_write_bytes_with_excluded_path_is_rejected(
    tmp_path: Path, prefix: bytes
) -> None:
    exclusions, cmake_pkg, _ = make_exclusions(tmp_path)
    raw = prefix + str(cmake_pkg / "bin").encode() + prefix
    operation = FileOperation(
        operation_id="op-write",
        sequence=1,
        node=NodeContext("main", "id", "host", None, None, None, None, None),
        phase="build",
        cwd=str(tmp_path),
        api="pathlib.write_bytes",
        parameters={
            "path": str(tmp_path / "out.bin"),
            "content_hex": raw.hex(),
        },
    )
    with pytest.raises(ExportError, match="binary file operation"):
        exclusions.rewrite_file_operation(operation, "write_bytes")


def test_removes_empty_path_list_elements_without_touching_others(
    tmp_path: Path,
) -> None:
    exclusions, cmake_pkg, _ = make_exclusions(tmp_path)
    assert exclusions.remove_from_path_list(f"::{cmake_pkg}::/usr/bin") == ":::/usr/bin"


def test_rewrites_environment_and_file_operation(tmp_path: Path) -> None:
    exclusions, cmake_pkg, _ = make_exclusions(tmp_path)
    executable = cmake_pkg / "bin" / "cmake"
    assert (
        exclusions.rewrite_environment_value(
            "CMAKE_COMMAND", str(executable), "env"
        )
        == "@@SNAPSHOT_EXTERNAL_EXECUTABLE:cmake@@"
    )
    assert (
        exclusions.rewrite_environment_value(
            "CMAKE_PREFIX_PATH",
            f"/opt:{cmake_pkg}",
            "env",
        )
        == "/opt"
    )
    operation = FileOperation(
        operation_id="op-1",
        sequence=1,
        node=NodeContext("main", "id", "host", None, None, None, None, None),
        phase="build",
        cwd=str(tmp_path),
        api="conan.save",
        parameters={
            "path": str(tmp_path / "file.txt"),
            "content": f"tool={executable}\n",
            "content_hex": f"tool={executable}\n".encode().hex(),
            "append": False,
            "encoding": "utf-8",
        },
    )
    rewritten = exclusions.rewrite_file_operation(operation, "save")
    assert "@@SNAPSHOT_EXTERNAL_EXECUTABLE:cmake@@" in rewritten.parameters["content"]
    assert "@@SNAPSHOT_EXTERNAL_EXECUTABLE:cmake@@" in bytes.fromhex(
        rewritten.parameters["content_hex"]
    ).decode("utf-8")
    with pytest.raises(ExportError, match="not allowed in file operation"):
        exclusions.rewrite_file_operation(
            FileOperation(
                operation_id="op-2",
                sequence=2,
                node=operation.node,
                phase="build",
                cwd=str(tmp_path),
                api="conan.mkdir",
                parameters={"path": str(cmake_pkg / "bin")},
            ),
            "mkdir",
        )
