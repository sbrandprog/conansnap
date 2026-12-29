from pathlib import Path
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.errors import ConfigError


def test_local_paths_are_resolved_from_config_directory(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    config_data["project"] = {"root": "./project", "recipe": "recipes/conanfile.py"}
    config_data["output"] = "./output/snapshot"
    config_data["conan"]["lockfile"] = "./locks/conan.lock"
    config_data["conan"]["profiles"] = {"host": "./profiles/host", "build": "default-build"}
    config_data["conan_home"] = {
        "path": "./home",
        "config_install": [
            {"source": "./config-dir", "type": "dir"},
            {"source": "./config-file", "type": "file"},
            {"source": "https://example.invalid/config.git", "type": "git"},
            {"source": "./local-repository", "type": "git"},
            {"source": "https://example.invalid/config.tgz", "type": "url"},
            {"source": "./local-config.tgz", "type": "url"},
        ],
    }
    config_data["prerequisites"] = {
        "system_roots": ["./sysroot"],
        "dependencies": [{"name": "openssl", "roots": ["./openssl"]}],
    }

    config = load_config(make_config_file(config_data)).config

    assert config.project.root == str(tmp_path / "project")
    assert config.project.recipe == str(tmp_path / "project" / "recipes" / "conanfile.py")
    assert config.output == str(tmp_path / "output" / "snapshot")
    assert config.conan.lockfile == str(tmp_path / "locks" / "conan.lock")
    assert config.conan.profiles.host == str(tmp_path / "profiles" / "host")
    assert config.conan.profiles.build == "default-build"
    assert config.conan_home.path == str(tmp_path / "home")
    sources = config.conan_home.config_install
    assert sources[0].source == str(tmp_path / "config-dir")
    assert sources[1].source == str(tmp_path / "config-file")
    assert sources[2].source == "https://example.invalid/config.git"
    assert sources[3].source == str(tmp_path / "local-repository")
    assert sources[4].source == "https://example.invalid/config.tgz"
    assert sources[5].source == str(tmp_path / "local-config.tgz")
    assert config.prerequisites.system_roots == [str(tmp_path / "sysroot")]
    assert config.prerequisites.dependencies[0].roots == [str(tmp_path / "openssl")]


def test_missing_build_profile_inherits_resolved_host_profile(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    config_data["conan"]["profiles"] = {"host": "./profiles/host", "build": None}

    config = load_config(make_config_file(config_data)).config

    assert config.conan.profiles.build == str(tmp_path / "profiles" / "host")


def test_default_recipe_is_conanfile_py_inside_main_project_root(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    main_project_root = tmp_path / "project"
    main_project_root.mkdir()
    config_data["project"] = {"root": "./project"}

    config = load_config(make_config_file(config_data)).config

    assert config.project.root == str(main_project_root)
    assert config.project.recipe == str(main_project_root / "conanfile.py")


@pytest.mark.parametrize(
    "recipe",
    ["/absolute/conanfile.py", "C:\\absolute\\conanfile.py", "\\absolute\\conanfile.py"],
)
def test_absolute_recipe_is_rejected(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    recipe: str,
) -> None:
    config_data["project"] = {"root": "./project", "recipe": recipe}

    with pytest.raises(ConfigError, match="relative path"):
        load_config(make_config_file(config_data))


@pytest.mark.parametrize("recipe", ["../outside.py", "nested/../../outside.py", "."])
def test_recipe_cannot_leave_or_equal_main_project_root(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    recipe: str,
) -> None:
    main_project_root = tmp_path / "project"
    main_project_root.mkdir()
    config_data["project"] = {"root": "./project", "recipe": recipe}

    with pytest.raises(ConfigError, match="project"):
        load_config(make_config_file(config_data))


def test_recipe_cannot_escape_main_project_root_through_symlink(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    main_project_root = tmp_path / "project"
    main_project_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "conanfile.py").write_text("", encoding="utf-8")
    (main_project_root / "link").symlink_to(outside, target_is_directory=True)
    config_data["project"] = {"root": "./project", "recipe": "link/conanfile.py"}

    with pytest.raises(ConfigError, match="outside project root"):
        load_config(make_config_file(config_data))


def test_recipe_directory_is_rejected(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    main_project_root = tmp_path / "project"
    recipe_dir = main_project_root / "subdir"
    recipe_dir.mkdir(parents=True)
    config_data["project"] = {"root": "./project", "recipe": "subdir"}

    with pytest.raises(ConfigError, match="not a directory"):
        load_config(make_config_file(config_data))


def test_recipe_with_nul_byte_has_config_error(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    main_project_root = tmp_path / "project"
    main_project_root.mkdir()
    config_data["project"] = {"root": "./project", "recipe": "bad\x00recipe.py"}

    with pytest.raises(ConfigError, match="canonicalize"):
        load_config(make_config_file(config_data))


def test_source_root_key_is_rejected(
    config_data: dict[str, Any], make_config_file: Any
) -> None:
    config_data["project"] = {"root": ".", "source_root": "."}

    with pytest.raises(ConfigError):
        load_config(make_config_file(config_data))


def test_non_path_values_are_not_resolved(
    config_data: dict[str, Any], make_config_file: Any
) -> None:
    config_data["conan"]["options"] = {"host": {"custom": "./relative"}}
    config_data["environment"] = {"VALUE": "./relative"}
    config_data["cleanup"] = {"rules": [{"glob": "./**/*.bak"}, {"regex": "./file"}]}
    config_data["generated_capture"] = [{"glob": "./**/*.capture"}]
    config_data["artifacts"]["globs"] = ["./artifacts/*.zip"]

    config = load_config(make_config_file(config_data)).config

    assert config.conan.options.host["custom"] == "./relative"
    assert config.environment["VALUE"] == "./relative"
    assert config.cleanup.rules[0].glob == "./**/*.bak"
    assert config.cleanup.rules[1].regex == "./file"
    assert config.generated_capture[0].glob == "./**/*.capture"
    assert config.artifacts.globs == ["./artifacts/*.zip"]
