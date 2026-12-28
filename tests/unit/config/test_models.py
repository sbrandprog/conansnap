from typing import Any

import pytest
from pydantic import ValidationError

from conansnap.config.models import (
    ArtifactsConfig,
    CleanupConfig,
    CleanupRule,
    CleanupSelector,
    ConansnapConfig,
    GeneratedCaptureRule,
)


@pytest.mark.parametrize("data", [{}, {"glob": "**/*.bak", "regex": ".*"}])
def test_cleanup_rule_requires_exactly_one_engine(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CleanupRule.model_validate(data)


def test_cleanup_rule_rejects_invalid_regex() -> None:
    with pytest.raises(ValidationError, match="invalid regular expression"):
        CleanupRule.model_validate({"regex": "["})


def test_cleanup_rule_rejects_invalid_glob() -> None:
    with pytest.raises(ValidationError):
        CleanupRule.model_validate({"glob": "[z-a]"})


def test_generated_capture_rejects_invalid_glob() -> None:
    with pytest.raises(ValidationError):
        GeneratedCaptureRule.model_validate({"glob": "[z-a]"})


def test_cleanup_allowlist_rejects_invalid_globs() -> None:
    with pytest.raises(ValidationError):
        CleanupConfig.model_validate({"allowlist": ["[z-a]"]})
    with pytest.raises(ValidationError):
        CleanupConfig.model_validate(
            {
                "overrides": [
                    {
                        "select": {"main": True},
                        "settings": {"allowlist": ["[z-a]"]},
                    }
                ]
            }
        )


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"main": False},
        {"main": True, "package": "fmt"},
        {"main": True, "context": "host"},
        {"version": "1.0"},
    ],
)
def test_cleanup_selector_validation(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CleanupSelector.model_validate(data)


@pytest.mark.parametrize(
    "data",
    [
        {"main": True},
        {"package": "fmt"},
        {"package": "fmt", "version": "1.0", "context": "host"},
    ],
)
def test_valid_cleanup_selectors(data: dict[str, Any]) -> None:
    CleanupSelector.model_validate(data)


@pytest.mark.parametrize(
    "target_name", ["", ".", "..", "dir/file", "dir\\file", "/file", "C:\\file"]
)
def test_generated_capture_target_name_is_single_file_name(target_name: str) -> None:
    with pytest.raises(ValidationError):
        GeneratedCaptureRule.model_validate({"glob": "**/*.capture", "target_name": target_name})


def test_generated_capture_defaults() -> None:
    rule = GeneratedCaptureRule.model_validate({"glob": "**/*.capture"})

    assert rule.target_name is None
    assert rule.required is True


@pytest.mark.parametrize("pattern", ["/*.deb", "C:\\packages\\*.deb", "\\packages\\*.deb"])
def test_artifact_globs_must_be_relative(pattern: str) -> None:
    with pytest.raises(ValidationError):
        ArtifactsConfig.model_validate({"globs": [pattern]})


@pytest.mark.parametrize("globs", [[], [""]])
def test_artifact_globs_must_be_non_empty(globs: list[str]) -> None:
    with pytest.raises(ValidationError):
        ArtifactsConfig.model_validate({"globs": globs})


def test_cleanup_override_cannot_define_nested_overrides(config_data: dict[str, Any]) -> None:
    config_data["cleanup"] = {
        "overrides": [{"select": {"main": True}, "settings": {"overrides": []}}]
    }

    with pytest.raises(ValidationError):
        ConansnapConfig.model_validate(config_data)


def test_options_and_environment_allow_arbitrary_string_keys(config_data: dict[str, Any]) -> None:
    config_data["conan"]["options"] = {
        "host": {"&:shared": "False", "fmt/*:header_only": "False"},
        "build": {"custom": "value"},
    }
    config_data["environment"] = {"CUSTOM_PATH": "/literal/$VALUE"}

    config = ConansnapConfig.model_validate(config_data)

    assert config.conan.options.host["&:shared"] == "False"
    assert config.environment["CUSTOM_PATH"] == "/literal/$VALUE"
