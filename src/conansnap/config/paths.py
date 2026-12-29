import os
import re
from pathlib import Path

from conansnap.config.models import ConansnapConfig, ConfigInstallSource
from conansnap.errors import ConfigError

_REMOTE_GIT_SOURCE = re.compile(r"^[^/\\]+@[^/\\]+:")


def is_local_config_install_source(source: ConfigInstallSource) -> bool:
    if source.type in {"dir", "file"}:
        return True
    if "://" in source.source:
        return False
    if source.type == "git" and _REMOTE_GIT_SOURCE.match(source.source) is not None:
        return False
    return True


def absolute_path(value: str | Path, base_dir: Path) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = base_dir / path
    return Path(os.path.abspath(path))


def is_profile_path(value: str) -> bool:
    return Path(value).is_absolute() or "/" in value or "\\" in value


def resolve_config_paths(config: ConansnapConfig, config_dir: Path) -> ConansnapConfig:
    resolved = config.model_copy(deep=True)

    main_project_root = absolute_path(resolved.project.root, config_dir)
    recipe_path = absolute_path(resolved.project.recipe, main_project_root)
    try:
        canonical_root = main_project_root.resolve(strict=False)
        canonical_recipe = recipe_path.resolve(strict=False)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ConfigError(
            f"Failed to canonicalize main project paths: root={main_project_root}, "
            f"recipe={recipe_path}: {exc}"
        ) from exc
    try:
        canonical_recipe.relative_to(canonical_root)
    except ValueError as exc:
        raise ConfigError(
            f"Project recipe path {recipe_path} is outside project root {main_project_root}"
        ) from exc
    if canonical_recipe == canonical_root:
        raise ConfigError(
            f"Project recipe path {recipe_path} must point to a file inside project root "
            f"{main_project_root}"
        )
    if recipe_path.is_dir():
        raise ConfigError(
            f"Project recipe path {recipe_path} must point to a recipe file, not a directory"
        )
    resolved.project = resolved.project.model_copy(
        update={"root": str(main_project_root), "recipe": str(recipe_path)}
    )

    resolved.output = str(absolute_path(resolved.output, config_dir))
    resolved.conan.lockfile = str(absolute_path(resolved.conan.lockfile, config_dir))

    host_profile = resolved.conan.profiles.host
    if is_profile_path(host_profile):
        resolved.conan.profiles.host = str(absolute_path(host_profile, config_dir))

    build_profile = resolved.conan.profiles.build
    if build_profile is None:
        resolved.conan.profiles.build = resolved.conan.profiles.host
    elif is_profile_path(build_profile):
        resolved.conan.profiles.build = str(absolute_path(build_profile, config_dir))

    if resolved.conan_home.path is not None:
        resolved.conan_home.path = str(absolute_path(resolved.conan_home.path, config_dir))

    for source in resolved.conan_home.config_install:
        if is_local_config_install_source(source):
            source.source = str(absolute_path(source.source, config_dir))

    resolved.prerequisites.system_roots = [
        str(absolute_path(root, config_dir)) for root in resolved.prerequisites.system_roots
    ]
    for dependency in resolved.prerequisites.dependencies:
        dependency.roots = [str(absolute_path(root, config_dir)) for root in dependency.roots]

    return resolved
