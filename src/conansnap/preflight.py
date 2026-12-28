import os
from dataclasses import dataclass
from pathlib import Path

from conansnap.config.loader import LoadedConfig
from conansnap.config.paths import is_local_config_install_source, is_profile_path
from conansnap.errors import PreflightError
from conansnap.layout import ExportLayout
from conansnap.platforms.base import PlatformAdapter


@dataclass(frozen=True)
class PreflightResult:
    output: Path
    conan_home: Path
    user_conan_home: Path
    protected_paths: frozenset[Path]


def user_conan_home() -> Path:
    configured = os.environ.get("CONAN_HOME")
    return Path(configured) if configured is not None else Path.home() / ".conan2"


def paths_overlap(first: Path, second: Path) -> bool:
    return first == second or first in second.parents or second in first.parents


def _validate_no_overlap(
    output: Path, protected_paths: frozenset[Path], original_paths: dict[Path, Path]
) -> None:
    for protected in protected_paths:
        if paths_overlap(output, protected):
            original = original_paths.get(protected, protected)
            raise PreflightError(
                f"Output path {output} overlaps protected path {original} (canonical: {protected})"
            )


def _recipe_directory(loaded: LoadedConfig) -> Path:
    recipe = Path(loaded.config.project.recipe)
    return recipe if recipe.is_dir() else recipe.parent


def _protected_paths(
    loaded: LoadedConfig,
    layout: ExportLayout,
    user_home: Path,
) -> list[Path]:
    config = loaded.config
    paths = [
        _recipe_directory(loaded),
        Path(config.project.source_root or _recipe_directory(loaded)),
        loaded.path,
        layout.conan_home,
        user_home,
        layout.staging,
        layout.verify_root,
        Path(config.conan.lockfile),
        layout.debug_base,
    ]
    if layout.debug_root is not None:
        paths.append(layout.debug_root)

    for profile in (config.conan.profiles.host, config.conan.profiles.build):
        if profile is not None and is_profile_path(profile):
            paths.append(Path(profile))

    for source in config.conan_home.config_install:
        if is_local_config_install_source(source):
            paths.append(Path(source.source))

    paths.extend(Path(root) for root in config.prerequisites.system_roots)
    for dependency in config.prerequisites.dependencies:
        paths.extend(Path(root) for root in dependency.roots)
    return paths


def _validate_debug_paths(
    loaded: LoadedConfig,
    layout: ExportLayout,
    user_home: Path,
    canonical: dict[Path, Path],
) -> None:
    sensitive = {
        _recipe_directory(loaded),
        Path(loaded.config.project.source_root or _recipe_directory(loaded)),
        layout.conan_home,
        user_home,
        layout.staging,
    }
    debug_paths = [layout.debug_base]
    if layout.debug_root is not None:
        debug_paths.append(layout.debug_root)
    for debug_path in debug_paths:
        canonical_debug = canonical[debug_path]
        for sensitive_path in sensitive:
            canonical_sensitive = canonical.get(sensitive_path, sensitive_path)
            if paths_overlap(canonical_debug, canonical_sensitive):
                raise PreflightError(
                    f"Debug path {debug_path} overlaps protected working path {sensitive_path}"
                )


def _validate_verify_paths(
    loaded: LoadedConfig,
    layout: ExportLayout,
    user_home: Path,
    canonical: dict[Path, Path],
) -> None:
    verify_root = canonical[layout.verify_root]
    sensitive = (
        layout.output,
        _recipe_directory(loaded),
        Path(loaded.config.project.source_root or _recipe_directory(loaded)),
        layout.conan_home,
        user_home,
        layout.staging,
    )
    for sensitive_path in sensitive:
        if paths_overlap(verify_root, canonical[sensitive_path]):
            raise PreflightError(
                f"Verification root {layout.verify_root} overlaps protected working path "
                f"{sensitive_path}"
            )


def validate_debug_paths(
    loaded: LoadedConfig,
    layout: ExportLayout,
    platform: PlatformAdapter,
    user_home: Path | None = None,
) -> None:
    selected_user_home = user_conan_home() if user_home is None else user_home
    candidates = set(_protected_paths(loaded, layout, selected_user_home))
    candidates.update({layout.output, selected_user_home, layout.conan_home})
    canonical = {path: platform.canonical_path(path) for path in candidates}
    output = canonical[layout.output]
    if output == Path(output.anchor):
        raise PreflightError(f"Output path must not be a filesystem root: {layout.output}")
    debug_paths = [layout.debug_base]
    if layout.debug_root is not None:
        debug_paths.append(layout.debug_root)
    for debug_path in debug_paths:
        canonical_debug = canonical[debug_path]
        if paths_overlap(output, canonical_debug):
            raise PreflightError(
                f"Output path {output} overlaps debug path {debug_path} "
                f"(canonical: {canonical_debug})"
            )
    _validate_debug_paths(loaded, layout, selected_user_home, canonical)


def validate_preflight(
    loaded: LoadedConfig,
    layout: ExportLayout,
    platform: PlatformAdapter,
    user_home: Path | None = None,
) -> PreflightResult:
    selected_user_home = user_conan_home() if user_home is None else user_home
    candidates = set(_protected_paths(loaded, layout, selected_user_home))
    candidates.update({layout.output, selected_user_home, layout.conan_home})
    canonical = {path: platform.canonical_path(path) for path in candidates}

    output = canonical[layout.output]
    if output == Path(output.anchor):
        raise PreflightError(f"Output path must not be a filesystem root: {layout.output}")

    conan_home = canonical[layout.conan_home]
    canonical_user_home = canonical[selected_user_home]
    if paths_overlap(conan_home, canonical_user_home):
        raise PreflightError(
            f"Isolated CONAN_HOME {layout.conan_home} overlaps user CONAN_HOME {selected_user_home}"
        )

    protected_original = set(_protected_paths(loaded, layout, selected_user_home))
    protected_paths = frozenset(canonical[path] for path in protected_original)
    original_paths = {canonical[path]: path for path in protected_original}
    _validate_no_overlap(output, protected_paths, original_paths)
    _validate_debug_paths(loaded, layout, selected_user_home, canonical)
    _validate_verify_paths(loaded, layout, selected_user_home, canonical)

    return PreflightResult(
        output=output,
        conan_home=conan_home,
        user_conan_home=canonical_user_home,
        protected_paths=protected_paths,
    )
