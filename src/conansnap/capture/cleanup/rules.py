from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Protocol

from conansnap.capture.cleanup.builtins import BUILTIN_CLEANERS, BUILTIN_NAMES
from conansnap.config.models import (
    CleanupConfig,
    CleanupOverride,
    CleanupRule,
)
from conansnap.diagnostics.actions import log_event
from conansnap.matching import GlobMatcher, PathMatcher, RegexMatcher
from conansnap.model.graph import NodeContext


class Cleaner(Protocol):
    name: str

    def matches(self, relative_path: PurePosixPath, is_dir: bool) -> bool:
        pass


@dataclass(frozen=True)
class ResolvedCleanup:
    enabled: bool
    builtins: frozenset[str]
    rules: tuple[PathMatcher, ...]
    allowlist: tuple[PathMatcher, ...]


def parse_reference(reference: str) -> tuple[str, str | None]:
    without_revision = reference.split("#", 1)[0]
    without_user = without_revision.split("@", 1)[0]
    if "/" in without_user:
        name, version = without_user.split("/", 1)
        return name, version
    return without_user, None


def _compile_rules(rules: list[CleanupRule]) -> tuple[PathMatcher, ...]:
    compiled: list[PathMatcher] = []
    for rule in rules:
        if rule.glob is not None:
            compiled.append(GlobMatcher(rule.glob))
        elif rule.regex is not None:
            compiled.append(RegexMatcher(rule.regex))
    return tuple(compiled)


def _compile_allowlist(patterns: list[str]) -> tuple[PathMatcher, ...]:
    return tuple(GlobMatcher(pattern) for pattern in patterns)


def _override_matches(override: CleanupOverride, node: NodeContext) -> bool:
    selector = override.select
    if selector.main:
        return node.consumer
    if node.consumer:
        return False
    name, version = parse_reference(node.reference)
    if selector.package != name:
        return False
    if selector.version is not None and selector.version != version:
        return False
    if selector.context is not None and selector.context != node.context:
        return False
    return True


def _builtin_flags(config: CleanupConfig) -> dict[str, bool]:
    return {
        name: bool(getattr(config.builtins, name).enabled) for name in BUILTIN_NAMES
    }


def resolve_cleanup(config: CleanupConfig, node: NodeContext) -> ResolvedCleanup:
    enabled = config.enabled
    builtins = _builtin_flags(config)
    rules = _compile_rules(config.rules)
    allowlist = _compile_allowlist(config.allowlist)
    for override_index, override in enumerate(config.overrides):
        if not _override_matches(override, node):
            continue
        log_event(
            "CLEANUP",
            f"Applying cleanup override {override_index} for {node.reference}: "
            f"select={override.select.model_dump(mode='json', exclude_none=True)} "
            f"settings={override.settings.model_dump(mode='json', exclude_none=True)}",
            node=node.stable_id,
        )
        settings = override.settings
        if settings.enabled is not None:
            enabled = settings.enabled
        if settings.builtins is not None:
            for name in BUILTIN_NAMES:
                value = getattr(settings.builtins, name)
                if value is not None and value.enabled is not None:
                    builtins[name] = value.enabled
        if settings.rules is not None:
            rules = _compile_rules(settings.rules)
        if settings.allowlist is not None:
            allowlist = _compile_allowlist(settings.allowlist)
    active_builtins = frozenset(name for name, active in builtins.items() if active)
    return ResolvedCleanup(
        enabled=enabled,
        builtins=active_builtins,
        rules=rules,
        allowlist=allowlist,
    )


def active_cleaners(settings: ResolvedCleanup) -> tuple[Cleaner, ...]:
    builtins: list[Cleaner] = [
        BUILTIN_CLEANERS[name] for name in sorted(settings.builtins)
    ]
    custom: list[Cleaner] = [
        _MatcherCleaner(matcher) for matcher in settings.rules
    ]
    return tuple(builtins + custom)


class _MatcherCleaner:
    name = "custom"

    def __init__(self, matcher: PathMatcher) -> None:
        self._matcher = matcher

    def matches(self, relative_path: PurePosixPath, is_dir: bool) -> bool:
        del is_dir
        return self._matcher.matches(relative_path.as_posix())
