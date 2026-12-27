from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from conansnap.config.models import ConansnapConfig
from conansnap.config.paths import resolve_config_paths
from conansnap.errors import ConfigError


@dataclass(frozen=True)
class LoadedConfig:
    path: Path
    config: ConansnapConfig


def format_validation_error(error: ValidationError) -> str:
    messages: list[str] = []
    for item in error.errors():
        location = ".".join(str(part) for part in item["loc"]) or "<root>"
        messages.append(f"{location}: {item['msg']}")
    return "\n".join(f"  - {message}" for message in messages)


def load_config(path: Path) -> LoadedConfig:
    config_path = Path(path)
    if not config_path.is_file():
        raise ConfigError(f"Configuration file does not exist or is not a file: {config_path}")

    try:
        content = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ConfigError(f"Failed to read configuration file {config_path}: {exc}") from exc

    try:
        raw_config = yaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Failed to parse YAML configuration {config_path}: {exc}") from exc

    try:
        config = ConansnapConfig.model_validate(raw_config)
    except ValidationError as exc:
        details = format_validation_error(exc)
        raise ConfigError(f"Invalid configuration {config_path}:\n{details}") from exc

    resolved = resolve_config_paths(config, config_path.parent)
    return LoadedConfig(path=config_path, config=resolved)
