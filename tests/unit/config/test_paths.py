from pathlib import Path
from typing import Any

from conansnap.config.loader import load_config


def test_local_paths_are_resolved_from_config_directory(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    config_data["project"] = {"recipe": "./project/conanfile.py", "source_root": "./src"}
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

    assert config.project.recipe == str(tmp_path / "project" / "conanfile.py")
    assert config.project.source_root == str(tmp_path / "src")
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


def test_default_source_root_uses_recipe_directory(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    recipe_dir = tmp_path / "project"
    recipe_dir.mkdir()
    config_data["project"] = {"recipe": "./project"}

    config = load_config(make_config_file(config_data)).config

    assert config.project.source_root == str(recipe_dir)


def test_default_source_root_uses_recipe_parent(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    recipe = tmp_path / "project" / "conanfile.py"
    recipe.parent.mkdir()
    recipe.write_text("", encoding="utf-8")
    config_data["project"] = {"recipe": "./project/conanfile.py"}

    config = load_config(make_config_file(config_data)).config

    assert config.project.source_root == str(recipe.parent)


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
