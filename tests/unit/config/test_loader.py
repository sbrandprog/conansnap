from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from conansnap.config.loader import load_config
from conansnap.config.models import ConansnapConfig
from conansnap.errors import ConfigError


def test_load_config_applies_defaults_and_returns_effective_config(
    config_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded = load_config(make_config_file(config_data))
    config = loaded.config

    assert loaded.path == tmp_path / "conansnap.yaml"
    assert config.version == 1
    assert config.project.root == str(tmp_path)
    assert config.project.recipe == str(tmp_path / "conanfile.py")
    assert config.conan.profiles.build == "default"
    assert config.conan.options.host == {}
    assert config.conan.options.build == {}
    assert config.external_tools.exclude == []
    assert config.prerequisites.system_roots == []
    assert config.environment == {}
    assert config.generated_capture == []
    assert config.debug.enabled is False


def test_cleanup_defaults(config_data: dict[str, Any], make_config_file: Any) -> None:
    config = load_config(make_config_file(config_data)).config

    assert config.cleanup.enabled is True
    assert config.cleanup.builtins.docs.enabled is True
    assert config.cleanup.builtins.ci.enabled is True
    assert config.cleanup.builtins.vcs.enabled is True
    assert config.cleanup.builtins.conan.enabled is True
    assert config.cleanup.builtins.just.enabled is True
    assert config.cleanup.builtins.license.enabled is False
    assert config.cleanup.rules == []
    assert config.cleanup.allowlist == []
    assert config.cleanup.overrides == []


@pytest.mark.parametrize(
    "path",
    [
        ("version",),
        ("project", "root"),
        ("output",),
        ("conan", "lockfile"),
        ("conan", "profiles", "host"),
        ("conan_home", "config_install"),
        ("artifacts", "globs"),
    ],
)
def test_required_fields(config_data: dict[str, Any], path: tuple[str, ...]) -> None:
    target = config_data
    for component in path[:-1]:
        target = target[component]
    del target[path[-1]]

    with pytest.raises(ValidationError):
        ConansnapConfig.model_validate(config_data)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("unknown",), True),
        (("project", "unknown"), True),
        (("conan", "profiles", "unknown"), True),
        (("cleanup", "unknown"), True),
        (("debug", "unknown"), True),
    ],
)
def test_unknown_keys_are_rejected(
    config_data: dict[str, Any], path: tuple[str, ...], value: Any
) -> None:
    target = config_data
    for component in path[:-1]:
        target = target.setdefault(component, {})
    target[path[-1]] = value

    with pytest.raises(ValidationError):
        ConansnapConfig.model_validate(config_data)


@pytest.mark.parametrize("version", [True, "1", 0, 2, 1.0])
def test_only_integer_version_1_is_supported(config_data: dict[str, Any], version: Any) -> None:
    config_data["version"] = version

    with pytest.raises(ValidationError):
        ConansnapConfig.model_validate(config_data)


def test_config_install_must_not_be_empty(config_data: dict[str, Any]) -> None:
    config_data["conan_home"]["config_install"] = []

    with pytest.raises(ValidationError):
        ConansnapConfig.model_validate(config_data)


def test_invalid_yaml_has_config_error(tmp_path: Path) -> None:
    path = tmp_path / "conansnap.yaml"
    path.write_text("version: [\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="Failed to parse YAML"):
        load_config(path)


def test_missing_file_has_config_error(tmp_path: Path) -> None:
    path = tmp_path / "missing.yaml"

    with pytest.raises(ConfigError, match=str(path)):
        load_config(path)


def test_non_mapping_yaml_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "conansnap.yaml"
    path.write_text(yaml.safe_dump(["not", "a", "mapping"]), encoding="utf-8")

    with pytest.raises(ConfigError, match="Invalid configuration"):
        load_config(path)
