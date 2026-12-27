import os
import re
from pathlib import Path

from conansnap.config.models import ConansnapConfig, ConfigInstallSource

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

    resolved.project.recipe = str(absolute_path(resolved.project.recipe, config_dir))
    recipe_path = Path(resolved.project.recipe)
    if resolved.project.source_root is None:
        source_root = recipe_path if recipe_path.is_dir() else recipe_path.parent
        resolved.project.source_root = str(source_root)
    else:
        resolved.project.source_root = str(absolute_path(resolved.project.source_root, config_dir))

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
