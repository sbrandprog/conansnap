import json
from pathlib import Path, PurePosixPath

from conansnap.relocation.roots import RootRegistry
from conansnap.relocation.text import (
    relocate_cmake_text,
    relocate_json_text,
    relocate_plain_text,
    relocate_shell_text,
)


def registry(tmp_path: Path, name: str = "root with space") -> RootRegistry:
    result = RootRegistry()
    result.add_snapshot("main", tmp_path / name, PurePosixPath("work/main"))
    return result


def test_plain_text_relocation_respects_component_boundary(tmp_path: Path) -> None:
    root = tmp_path / "root"
    roots = RootRegistry()
    roots.add_snapshot("main", root, PurePosixPath("work/main"))

    text = f"A={root}/file B={root}abc C={root}+suffix D={root}"

    assert relocate_plain_text(text, roots) == (
        f"A=@@SNAPSHOT_ROOT:main@@/file B={root}abc C={root}+suffix "
        "D=@@SNAPSHOT_ROOT:main@@"
    )


def test_shell_relocation_inside_quotes(tmp_path: Path) -> None:
    root = tmp_path / "root with space"
    roots = registry(tmp_path)

    double = f'cmake -S "{root}/source" -B "{root}/build"'
    single = f"cmake -S '{root}/source'"

    assert relocate_shell_text(double, roots) == (
        'cmake -S "@@SNAPSHOT_ROOT:main@@/source" -B "@@SNAPSHOT_ROOT:main@@/build"'
    )
    assert relocate_shell_text(single, roots) == "cmake -S '@@SNAPSHOT_ROOT:main@@/source'"


def test_shell_relocation_quotes_unquoted_placeholder(tmp_path: Path) -> None:
    root = tmp_path / "root with space"
    escaped = str(root).replace(" ", "\\ ")
    roots = registry(tmp_path)

    command = f"cmake -S {escaped}/source --prefix={escaped}/install"

    assert relocate_shell_text(command, roots) == (
        'cmake -S "@@SNAPSHOT_ROOT:main@@"/source --prefix="@@SNAPSHOT_ROOT:main@@"/install'
    )


def test_shell_relocation_does_not_match_similar_component(tmp_path: Path) -> None:
    root = tmp_path / "root"
    roots = registry(tmp_path, "root")
    command = f"printf {root}abc"

    assert relocate_shell_text(command, roots) == command


def test_shell_relocation_does_not_match_escaped_path_continuation(tmp_path: Path) -> None:
    root = tmp_path / "root"
    roots = registry(tmp_path, "root")
    command = f"printf {root}\\ suffix"

    assert relocate_shell_text(command, roots) == command


def test_shell_relocation_matches_double_quoted_escaped_root(tmp_path: Path) -> None:
    root = tmp_path / 'a$b`c\\d"e'
    roots = registry(tmp_path, root.name)
    escaped_root = str(root).replace("\\", "\\\\").replace("$", "\\$")
    escaped_root = escaped_root.replace("`", "\\`").replace('"', '\\"')

    assert relocate_shell_text(f'printf "%s" "{escaped_root}/file"', roots) == (
        'printf "%s" "@@SNAPSHOT_ROOT:main@@/file"'
    )


def test_cmake_relocation_handles_unquoted_and_quoted_paths(tmp_path: Path) -> None:
    roots = registry(tmp_path)
    root = tmp_path / "root with space"
    escaped_root = str(root).replace(" ", "\\ ")

    assert relocate_cmake_text(f"set(OUTPUT {escaped_root}/file)", roots) == (
        "set(OUTPUT @@SNAPSHOT_ROOT:main@@/file)"
    )
    assert relocate_cmake_text(f'set(OUTPUT "{root}/file")', roots) == (
        'set(OUTPUT "@@SNAPSHOT_ROOT:main@@/file")'
    )


def test_json_relocation_matches_escaped_path_inside_string(tmp_path: Path) -> None:
    roots = registry(tmp_path)
    root = tmp_path / "root with space"

    assert relocate_json_text(f'{{"path":"{root}/file","value":1}}', roots) == (
        '{"path":"@@SNAPSHOT_ROOT:main@@/file","value":1}'
    )


def test_json_relocation_decodes_unicode_escapes_and_surrogate_pairs(tmp_path: Path) -> None:
    root = tmp_path / "проект🚀"
    roots = registry(tmp_path, root.name)
    text = json.dumps({"build": f"{root}/file"})

    assert relocate_json_text(text, roots) == (
        '{"build": "@@SNAPSHOT_ROOT:main@@/file"}'
    )


def test_cmake_relocation_handles_bracket_arguments(tmp_path: Path) -> None:
    root = tmp_path / "root with space"
    roots = registry(tmp_path)
    text = f"set(OUTPUT [=[{root}/file]=])\nset(OTHER [==[{root}/other]==])"

    assert relocate_cmake_text(text, roots) == (
        "set(OUTPUT [=[@@SNAPSHOT_ROOT:main@@/file]=])\n"
        "set(OTHER [==[@@SNAPSHOT_ROOT:main@@/other]==])"
    )


def test_shell_relocation_recognizes_shell_delimiter(tmp_path: Path) -> None:
    root = tmp_path / "root"
    roots = registry(tmp_path, "root")

    assert relocate_shell_text(f"printf {root};printf next", roots) == (
        'printf "@@SNAPSHOT_ROOT:main@@";printf next'
    )
