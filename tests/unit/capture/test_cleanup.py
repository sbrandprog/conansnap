from pathlib import Path

import pytest

from conansnap.capture.cleanup.engine import cleanup_tree
from conansnap.capture.cleanup.rules import resolve_cleanup
from conansnap.config.models import CleanupConfig
from conansnap.errors import ExportError
from conansnap.model.graph import NodeContext


def make_node(
    reference: str = "main/1.0",
    context: str = "host",
    consumer: bool = True,
) -> NodeContext:
    return NodeContext(
        reference=reference,
        package_id="pid",
        context=context,
        recipe_folder=None,
        source_folder=None,
        build_folder=None,
        generators_folder=None,
        package_folder=None,
        consumer=consumer,
    )


def touch(root: Path, relative: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(relative, encoding="utf-8")
    return path


def test_builtin_cleanup_rules_and_license_conflict(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    touch(root, "README.md")
    touch(root, "docs/guide.md")
    touch(root, "LICENSE")
    touch(root, "LICENSE.md")
    touch(root, "COPYING")
    touch(root, "NOTICE")
    touch(root, ".gitlab-ci.yml")
    touch(root, "conanfile.py")
    touch(root, "conandata.yml")
    touch(root, "justfile")
    touch(root, "Justfile")
    touch(root, ".git/config")
    touch(root, "nested/.git/HEAD")
    touch(root, "src/main.c")
    (root / "empty").mkdir()

    cleanup_tree(root, CleanupConfig(), make_node())

    assert not (root / "README.md").exists()
    assert not (root / "docs").exists()
    assert not (root / ".gitlab-ci.yml").exists()
    assert not (root / "conanfile.py").exists()
    assert not (root / "conandata.yml").exists()
    assert not (root / "justfile").exists()
    assert not (root / "Justfile").exists()
    assert not (root / ".git").exists()
    assert not (root / "nested/.git").exists()
    assert not (root / "empty").exists()
    assert (root / "LICENSE").is_file()
    assert (root / "LICENSE.md").is_file()
    assert (root / "COPYING").is_file()
    assert (root / "NOTICE").is_file()
    assert (root / "src/main.c").is_file()

    root2 = tmp_path / "source2"
    root2.mkdir()
    touch(root2, "LICENSE")
    touch(root2, "src/main.c")
    cleanup_tree(
        root2,
        CleanupConfig(builtins={"license": {"enabled": True}}),
        make_node(),
    )
    assert not (root2 / "LICENSE").exists()
    assert (root2 / "src/main.c").is_file()


def test_custom_glob_regex_allowlist_and_empty_directories(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    touch(root, "root.bak")
    touch(root, "nested/file.bak")
    touch(root, "a/.pytest_cache/value")
    touch(root, "nested/.pytest_cache/value")
    touch(root, "README.md")
    touch(root, "keep/file.md")
    (root / "keep_empty").mkdir()
    (root / "removed_empty").mkdir()
    config = CleanupConfig(
        rules=[
            {"glob": "**/*.bak"},
            {"regex": r"(^|/)\.pytest_cache(/|$)"},
        ],
        allowlist=["README.md", "keep", "keep_empty"],
    )

    cleanup_tree(root, config, make_node())

    assert not (root / "root.bak").exists()
    assert not (root / "nested/file.bak").exists()
    assert not (root / "a").exists()
    assert not (root / "nested/.pytest_cache").exists()
    assert not (root / "removed_empty").exists()
    assert (root / "README.md").is_file()
    assert (root / "keep/file.md").is_file()
    assert (root / "keep_empty").is_dir()


def test_cleanup_overrides_and_disabled(tmp_path: Path) -> None:
    config = CleanupConfig(
        builtins={"docs": {"enabled": True}},
        overrides=[
            {
                "select": {"main": True},
                "settings": {"builtins": {"docs": {"enabled": False}}},
            },
            {
                "select": {"package": "lib", "version": "1.0", "context": "host"},
                "settings": {"enabled": False},
            },
            {
                "select": {"package": "lib", "version": "1.0", "context": "build"},
                "settings": {
                    "rules": [{"glob": "**/*.tmp"}],
                    "allowlist": ["keep.tmp"],
                },
            },
        ],
    )
    main_settings = resolve_cleanup(config, make_node())
    assert main_settings.enabled
    assert main_settings.builtins == frozenset({"ci", "conan", "just", "vcs"})

    lib_host = make_node("lib/1.0#rev", "host", consumer=False)
    assert not resolve_cleanup(config, lib_host).enabled

    lib_build = make_node("lib/1.0#rev", "build", consumer=False)
    build_settings = resolve_cleanup(config, lib_build)
    assert build_settings.enabled
    assert build_settings.builtins == frozenset(
        {"ci", "conan", "docs", "just", "vcs"}
    )
    assert all(rule.matches("a/file.tmp") for rule in build_settings.rules)
    assert any(pattern.matches("keep.tmp") for pattern in build_settings.allowlist)

    root = tmp_path / "main-source"
    root.mkdir()
    touch(root, "README.md")
    cleanup_tree(root, config, make_node())
    assert (root / "README.md").is_file()


def test_cleanup_allowlist_has_priority_inside_removed_directory(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    touch(root, "docs/guide.md")
    touch(root, "docs/keep.md")
    touch(root, "docs/nested/keep.txt")
    touch(root, "docs/nested/drop.txt")
    touch(root, ".git/HEAD")
    touch(root, ".git/config")
    config = CleanupConfig(
        rules=[{"glob": "docs"}],
        allowlist=["docs/keep.md", "docs/nested/keep.txt", ".git/config"],
    )

    cleanup_tree(root, config, make_node())

    assert not (root / "docs/guide.md").exists()
    assert not (root / "docs/nested/drop.txt").exists()
    assert (root / "docs/keep.md").is_file()
    assert (root / "docs/nested/keep.txt").is_file()
    assert not (root / ".git/HEAD").exists()
    assert (root / ".git/config").is_file()


def test_cleanup_rejects_symlinks(tmp_path: Path) -> None:
    root = tmp_path / "source"
    root.mkdir()
    (root / "real.txt").write_text("x", encoding="utf-8")
    (root / "link").symlink_to(root / "real.txt")
    with pytest.raises(ExportError, match="must not contain symbolic links"):
        cleanup_tree(root, CleanupConfig(), make_node())
