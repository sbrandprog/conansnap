from pathlib import Path, PurePosixPath

from conansnap.relocation.roots import RootRegistry
from conansnap.relocation.text import relocate_plain_text, relocate_shell_text


def registry(tmp_path: Path, name: str = "root with space") -> RootRegistry:
    result = RootRegistry()
    result.add_snapshot("main", tmp_path / name, PurePosixPath("work/main"))
    return result


def test_plain_text_relocation_respects_component_boundary(tmp_path: Path) -> None:
    root = tmp_path / "root"
    roots = RootRegistry()
    roots.add_snapshot("main", root, PurePosixPath("work/main"))

    text = f"A={root}/file B={root}abc C={root}"

    assert relocate_plain_text(text, roots) == (
        f"A=@@SNAPSHOT_ROOT:main@@/file B={root}abc C=@@SNAPSHOT_ROOT:main@@"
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
