import os
import re
from pathlib import Path

from conansnap.errors import ExportError
from conansnap.platforms.base import PlatformAdapter
from conansnap.relocation.roots import RootRegistry
from conansnap.relocation.text import relocate_plain_text
from conansnap.replay.external_tools import ExternalToolExclusions, is_path_list_variable

_PATH_TOKEN_STOP = frozenset("\"'` \t\r\n:;|&<>()[]{},=")
_FLAG_PREFIX = re.compile(r"^-{1,2}[A-Za-z][A-Za-z0-9_.-]*$")
_START_DELIMITERS = frozenset("\"'` \t\r\n:;|&<>()[]{},=")


def _expansion_ranges(text: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    index = 0
    length = len(text)
    while index < length:
        opener: str | None = None
        closer = ""
        if text.startswith("${", index):
            opener = "${"
            closer = "}"
        elif text.startswith("$(", index):
            opener = "$("
            closer = ")"
        if opener is None:
            index += 1
            continue
        depth = 1
        cursor = index + len(opener)
        while cursor < length and depth > 0:
            if text.startswith(opener, cursor):
                depth += 1
                cursor += len(opener)
                continue
            if text[cursor] == closer:
                depth -= 1
            cursor += 1
        ranges.append((index, cursor))
        index = cursor
    return ranges


def _inside_ranges(index: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start <= index < end for start, end in ranges)


def _is_absolute_path_start(
    text: str,
    index: int,
    ranges: list[tuple[int, int]],
) -> bool:
    if _inside_ranges(index, ranges):
        return False
    if index == 0:
        return True
    previous = text[index - 1]
    if previous in "})":
        return False
    if previous in _START_DELIMITERS:
        if previous == ":" and text[index : index + 2] == "//":
            return False
        return True
    cursor = index - 1
    while cursor >= 0 and text[cursor] not in _START_DELIMITERS:
        cursor -= 1
    prefix = text[cursor + 1 : index]
    if prefix == "@":
        return True
    return bool(_FLAG_PREFIX.fullmatch(prefix))


def _token_end(text: str, start: int) -> int:
    end = start + 1
    length = len(text)
    while end < length and text[end] not in _PATH_TOKEN_STOP:
        end += 1
    return end


def _scan_absolute_tokens(text: str) -> list[tuple[int, int]]:
    tokens: list[tuple[int, int]] = []
    ranges = _expansion_ranges(text)
    index = 0
    length = len(text)
    while index < length:
        if _inside_ranges(index, ranges):
            index += 1
            continue
        if (
            text[index : index + 7].lower() == "file://"
            and (index == 0 or text[index - 1] in _START_DELIMITERS)
        ):
            path_start = index + 7
            if (
                path_start < length
                and text[path_start] == "/"
                and not _inside_ranges(path_start, ranges)
            ):
                end = _token_end(text, path_start)
                if end - path_start > 1:
                    tokens.append((path_start, end))
                index = end
                continue
        if text[index] != "/":
            index += 1
            continue
        if not _is_absolute_path_start(text, index, ranges):
            index += 1
            continue
        end = _token_end(text, index)
        token = text[index:end]
        if len(token) > 1 and not token.startswith("//"):
            tokens.append((index, end))
        index = end
    return tokens


def _relocate_config_value(
    name: str,
    value: str,
    registry: RootRegistry,
    exclusions: ExternalToolExclusions,
) -> str:
    if is_path_list_variable(name):
        elements = value.split(os.pathsep)
        result: list[str] = []
        for element in elements:
            if not element:
                result.append("")
                continue
            if not element.startswith("/"):
                result.append(element)
                continue
            if exclusions.contains_path(element):
                raise ExportError(
                    f"Configuration environment variable {name} references "
                    f"excluded package path: {element}"
                )
            located = registry.locate(Path(element))
            if located is None:
                raise ExportError(
                    f"Configuration environment variable {name} contains an "
                    f"absolute path outside allowed roots: {element}"
                )
            try:
                result.append(located.value)
            except ExportError as exc:
                raise ExportError(
                    f"Configuration environment variable {name} contains a "
                    f"forbidden path: {element}"
                ) from exc
        return os.pathsep.join(result)

    tokens = _scan_absolute_tokens(value)
    if not tokens:
        return value
    pieces: list[str] = []
    cursor = 0
    for start, end in tokens:
        token = value[start:end]
        pieces.append(value[cursor:start])
        if exclusions.contains_path(token):
            raise ExportError(
                f"Configuration environment variable {name} references "
                f"excluded package path: {token}"
            )
        located = registry.locate(Path(token))
        if located is None:
            raise ExportError(
                f"Configuration environment variable {name} contains an "
                f"absolute path outside allowed roots: {token}"
            )
        try:
            pieces.append(located.value)
        except ExportError as exc:
            raise ExportError(
                f"Configuration environment variable {name} contains a forbidden "
                f"path: {token}"
            ) from exc
        cursor = end
    pieces.append(value[cursor:])
    return "".join(pieces)


def prepare_config_environment(
    values: dict[str, str],
    registry: RootRegistry,
    exclusions: ExternalToolExclusions,
) -> dict[str, str]:
    prepared: dict[str, str] = {}
    for name, value in values.items():
        prepared[name] = _relocate_config_value(name, value, registry, exclusions)
    return prepared


def relocate_recorded_path(
    value: str,
    registry: RootRegistry,
    platform: PlatformAdapter,
    preferred_node_id: str | None = None,
    exclusions: ExternalToolExclusions | None = None,
) -> str:
    cleaned = exclusions.remove_from_path_list(value) if exclusions is not None else value
    elements: list[str] = []
    for element in cleaned.split(os.pathsep):
        if not element:
            elements.append("")
            continue
        path = Path(element)
        if not path.is_absolute():
            elements.append(element)
            continue
        located = registry.locate(path, preferred_node_id=preferred_node_id)
        if located is not None:
            elements.append(located.value)
    elements.extend(path.as_posix() for path in platform.system_path())
    return os.pathsep.join(elements)


def replay_environment(
    recorded: dict[str, str],
    registry: RootRegistry,
    platform: PlatformAdapter,
    preferred_node_id: str | None = None,
    *,
    config_environment: dict[str, str] | None = None,
    exclusions: ExternalToolExclusions | None = None,
    host_environment: dict[str, str] | None = None,
    explicit_environment: tuple[str, ...] | set[str] | None = None,
) -> dict[str, str]:
    prepared_config = {} if config_environment is None else config_environment
    explicit_names = set(explicit_environment or ())
    environment: dict[str, str] = {}
    for name, value in recorded.items():
        if name in {"CONAN_HOME", "PWD", "PATH"}:
            continue
        if (
            host_environment is not None
            and host_environment.get(name) == value
            and name not in explicit_names
        ):
            continue
        rewritten = (
            exclusions.rewrite_environment_value(name, value, f"environment {name}")
            if exclusions is not None
            else value
        )
        environment[name] = relocate_plain_text(
            rewritten, registry, preferred_node_id
        )

    if "PATH" in prepared_config:
        environment["PATH"] = prepared_config["PATH"]
    elif "PATH" in recorded:
        environment["PATH"] = relocate_recorded_path(
            recorded["PATH"],
            registry,
            platform,
            preferred_node_id,
            exclusions,
        )
    else:
        environment["PATH"] = os.pathsep.join(
            path.as_posix() for path in platform.system_path()
        )

    for name, value in prepared_config.items():
        environment[name] = value
    return environment
