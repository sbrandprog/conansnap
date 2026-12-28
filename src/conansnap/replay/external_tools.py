import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from conansnap.errors import ExportError
from conansnap.model.file_ops import FileOperation
from conansnap.model.graph import NodeContext
from conansnap.platforms.base import PlatformAdapter
from conansnap.relocation.placeholders import external_executable_placeholder

BUILTIN_EXCLUDED_TOOLS = frozenset({"cmake", "ninja"})

_PATH_LIST_VARIABLES = frozenset(
    {
        "PATH",
        "LD_LIBRARY_PATH",
        "DYLD_LIBRARY_PATH",
        "DYLD_FALLBACK_LIBRARY_PATH",
        "LIBRARY_PATH",
        "CPATH",
        "C_INCLUDE_PATH",
        "CPLUS_INCLUDE_PATH",
        "OBJC_INCLUDE_PATH",
        "PKG_CONFIG_PATH",
        "CMAKE_PREFIX_PATH",
        "CMAKE_INCLUDE_PATH",
        "CMAKE_LIBRARY_PATH",
        "CMAKE_PROGRAM_PATH",
        "PYTHONPATH",
        "MANPATH",
        "INFOPATH",
        "XDG_DATA_DIRS",
        "XDG_CONFIG_DIRS",
    }
)

_PATH_TOKEN_STOP = frozenset("\"'` \t\r\n:;|&<>()[]{},=")
_BOUNDARY_DELIMITERS = frozenset("\"'` \t\r\n:;|&<>()[]{},=")
_FLAG_PREFIX = re.compile(r"^-{1,2}[A-Za-z][A-Za-z0-9_.-]*$")


def is_path_list_variable(name: str) -> bool:
    return name in _PATH_LIST_VARIABLES or name.endswith("_PATH")


def package_name(reference: str) -> str:
    without_revision = reference.split("#", 1)[0]
    without_user = without_revision.split("@", 1)[0]
    return without_user.split("/", 1)[0]


def _text_matches_path_start(text: str, index: int) -> bool:
    if index == 0:
        return True
    previous = text[index - 1]
    if previous in "})":
        return False
    if previous in _BOUNDARY_DELIMITERS:
        if previous == ":" and text[index : index + 2] == "//":
            return text[:index].lower().endswith("file:")
        return True
    if previous == "/" and text[:index].lower().endswith("file://"):
        return True
    cursor = index - 1
    while cursor >= 0 and text[cursor] not in _BOUNDARY_DELIMITERS:
        cursor -= 1
    prefix = text[cursor + 1 : index]
    if prefix == "@":
        return True
    return bool(_FLAG_PREFIX.fullmatch(prefix))


def _list_element_bounds(
    text: str,
    start: int,
    end: int,
    separators: str,
    *,
    skip_spaces: bool = False,
    allow_quoted_only: bool = False,
) -> tuple[int, int] | None:
    left = start
    right = end
    expanded_quotes = False
    if (
        left > 0
        and text[left - 1] in {"'", '"'}
        and right < len(text)
        and text[right] == text[left - 1]
    ):
        outside_left = text[left - 2] if left >= 2 else ""
        outside_right = text[right + 1] if right + 1 < len(text) else ""
        allowed_left = {"", "=", "[", "{", "("} | set(separators) | {" ", "\t"}
        allowed_right = {"", "]", "}", ")"} | set(separators) | {" ", "\t"}
        if outside_left in allowed_left and outside_right in allowed_right:
            left -= 1
            right += 1
            expanded_quotes = True
    left_search = left
    if skip_spaces:
        while left_search > 0 and text[left_search - 1] in " \t":
            left_search -= 1
    if left_search > 0 and text[left_search - 1] in separators:
        return left_search - 1, right
    right_search = right
    if skip_spaces:
        while right_search < len(text) and text[right_search] in " \t":
            right_search += 1
    if right_search < len(text) and text[right_search] in separators:
        boundary = right_search + 1
        if skip_spaces:
            while boundary < len(text) and text[boundary] in " \t":
                boundary += 1
        return left, boundary
    if allow_quoted_only and expanded_quotes:
        return left, right
    return None


def _remove_text_element(
    text: str,
    start: int,
    end: int,
    separators: str = ":",
    *,
    skip_spaces: bool = False,
) -> str:
    bounds = _list_element_bounds(
        text, start, end, separators, skip_spaces=skip_spaces
    )
    if bounds is None:
        left, right = start, end
    else:
        left, right = bounds
    return text[:left] + text[right:]


@dataclass(frozen=True)
class ExcludedRoot:
    path: Path
    text: str
    canonical: Path


@dataclass(frozen=True)
class ExcludedTool:
    node_id: str
    name: str
    roots: tuple[ExcludedRoot, ...]

    def classify(self, path_text: str) -> "ExcludedPath | None":
        path = Path(path_text)
        if not path.is_absolute():
            return None
        normalized = Path(os.path.abspath(path))
        matched_root: ExcludedRoot | None = None
        matched_relative: Path | None = None
        for root in self.roots:
            for candidate_root in (root.path, root.canonical):
                try:
                    relative = normalized.relative_to(candidate_root)
                except ValueError:
                    continue
                if matched_root is None or len(str(root.canonical)) > len(
                    str(matched_root.canonical)
                ):
                    matched_root = root
                    matched_relative = relative
        if matched_root is None or matched_relative is None:
            return None
        if matched_relative == Path("."):
            return ExcludedPath(self, matched_root, normalized, None, "root")
        candidate: Path | None = None
        for root in self.roots:
            for root_path in (root.path, root.canonical):
                attempt = root_path / matched_relative
                if attempt.exists():
                    candidate = attempt
                    break
            if candidate is not None:
                break
        if candidate is None:
            candidate = normalized
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return ExcludedPath(
                self,
                matched_root,
                normalized,
                candidate.name,
                "executable",
            )
        return ExcludedPath(self, matched_root, normalized, None, "resource")


@dataclass(frozen=True)
class ExcludedPath:
    tool: ExcludedTool
    root: ExcludedRoot
    path: Path
    basename: str | None
    kind: str


@dataclass(frozen=True)
class PathOccurrence:
    start: int
    end: int
    path_text: str
    excluded: ExcludedPath


class ExternalToolExclusions:
    def __init__(
        self,
        excluded_node_ids: frozenset[str],
        tools: tuple[ExcludedTool, ...],
        platform: PlatformAdapter,
    ) -> None:
        self.excluded_node_ids = excluded_node_ids
        self.tools = tools
        self.platform = platform
        self._root_texts = sorted(
            {
                text
                for tool in tools
                for root in tool.roots
                for text in (root.text, root.canonical.as_posix())
                if text
            },
            key=len,
            reverse=True,
        )

    @property
    def package_roots(self) -> tuple[Path, ...]:
        seen: set[Path] = set()
        paths: list[Path] = []
        for tool in self.tools:
            for root in tool.roots:
                if root.canonical not in seen:
                    seen.add(root.canonical)
                    paths.append(root.canonical)
        return tuple(paths)

    def classify_path(self, path_text: str) -> ExcludedPath | None:
        for tool in self.tools:
            matched = tool.classify(path_text)
            if matched is not None:
                return matched
        return None

    def contains_path(self, path_text: str) -> bool:
        return self.classify_path(path_text) is not None

    def _scan(self, text: str) -> list[PathOccurrence]:
        if not self._root_texts:
            return []
        found: dict[int, PathOccurrence] = {}
        for root_text in self._root_texts:
            search_start = 0
            while True:
                index = text.find(root_text, search_start)
                if index < 0:
                    break
                search_start = index + 1
                if not _text_matches_path_start(text, index):
                    continue
                end = index + len(root_text)
                while end < len(text) and text[end] not in _PATH_TOKEN_STOP:
                    end += 1
                path_text = text[index:end]
                excluded = self.classify_path(path_text)
                if excluded is None:
                    continue
                existing = found.get(index)
                if existing is None or end > existing.end:
                    found[index] = PathOccurrence(index, end, path_text, excluded)
        return sorted(found.values(), key=lambda item: item.start)

    def _ensure_clean(self, text: str, context: str) -> None:
        occurrences = self._scan(text)
        if occurrences:
            raise ExportError(
                f"Excluded package path remains after postprocessing in {context}: "
                f"{occurrences[0].path_text}"
            )

    def ensure_clean_text(self, text: str, context: str) -> None:
        self._ensure_clean(text, context)

    def check_cwd(self, cwd: str, context: str) -> str:
        if self.contains_path(cwd):
            raise ExportError(
                f"Excluded package path is not allowed in cwd for {context}: {cwd}"
            )
        return cwd

    def remove_from_path_list(self, value: str) -> str:
        elements = value.split(os.pathsep)
        kept: list[str] = []
        for element in elements:
            if element and element.startswith("/") and self.contains_path(element):
                continue
            kept.append(element)
        return os.pathsep.join(kept)

    def _rewrite_generic_text(
        self,
        text: str,
        context: str,
        *,
        path_list_context: bool = False,
        executable_as_placeholder: bool = True,
        separators: str = ":",
        skip_spaces: bool = False,
    ) -> str:
        occurrences = self._scan(text)
        if not occurrences:
            return text
        result = text
        for occurrence in reversed(occurrences):
            excluded = occurrence.excluded
            if excluded.kind == "executable" and excluded.basename is not None:
                if executable_as_placeholder:
                    replacement = external_executable_placeholder(excluded.basename)
                else:
                    replacement = excluded.basename
                result = (
                    result[: occurrence.start]
                    + replacement
                    + result[occurrence.end :]
                )
                continue
            bounds = _list_element_bounds(
                result,
                occurrence.start,
                occurrence.end,
                separators,
                skip_spaces=skip_spaces,
                allow_quoted_only=path_list_context,
            )
            if path_list_context and bounds is None:
                bounds = (occurrence.start, occurrence.end)
            if bounds is not None:
                result = result[: bounds[0]] + result[bounds[1] :]
                continue
            raise ExportError(
                f"Non-executable excluded package reference is not allowed in {context}: "
                f"{occurrence.path_text}"
            )
        self._ensure_clean(result, context)
        return result

    def _rewrite_generated_shell_line(
        self,
        line: str,
        context: str,
    ) -> str:
        match = re.match(
            r"^(\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\+?=\s*)(.*)$",
            line,
        )
        if match is not None and is_path_list_variable(match.group(2)):
            prefix = match.group(1)
            value = match.group(3)
            rewritten = self._rewrite_generic_text(
                value,
                context,
                path_list_context=True,
                separators=":;",
                skip_spaces=True,
            )
            return prefix + rewritten
        return self._rewrite_generic_text(
            line, context, separators=":;", skip_spaces=True
        )

    def _rewrite_generated_json_path_lists(self, text: str, context: str) -> str:
        string = r'"(?:\\.|[^"\\])*"'
        pattern = re.compile(rf"({string})(\s*:\s*)({string})")

        def replace(match: re.Match[str]) -> str:
            raw_name, separator, raw_value = match.groups()
            try:
                name = json.loads(raw_name)
                value = json.loads(raw_value)
            except json.JSONDecodeError as exc:
                raise ExportError(f"Invalid JSON generated content in {context}: {exc}") from exc
            if not isinstance(name, str) or not isinstance(value, str):
                return match.group(0)
            if not is_path_list_variable(name) or not self._scan(value):
                return match.group(0)
            rewritten = self.rewrite_environment_value(name, value, context)
            encoded = json.dumps(rewritten, ensure_ascii=False)
            return f"{raw_name}{separator}{encoded}"

        return pattern.sub(replace, text)

    def rewrite_generated_text(
        self,
        text: str,
        text_format: str,
        context: str,
    ) -> str:
        if not self._root_texts:
            return text
        if text_format == "shell":
            lines = text.splitlines(keepends=True)
            rewritten_lines: list[str] = []
            for line in lines:
                if line.endswith("\r\n"):
                    body = line[:-2]
                    ending = "\r\n"
                elif line.endswith("\n"):
                    body = line[:-1]
                    ending = "\n"
                elif line.endswith("\r"):
                    body = line[:-1]
                    ending = "\r"
                else:
                    body = line
                    ending = ""
                rewritten_lines.append(
                    self._rewrite_generated_shell_line(body, context) + ending
                )
            result = "".join(rewritten_lines)
            self._ensure_clean(result, context)
            return result
        if text_format == "json":
            text = self._rewrite_generated_json_path_lists(text, context)
        separators = {"cmake": ";", "json": ","}.get(text_format, ":")
        return self._rewrite_generic_text(
            text,
            context,
            separators=separators,
            skip_spaces=text_format in {"cmake", "json"},
        )

    def _shell_command_ranges(self, text: str) -> list[tuple[int, int, str]]:
        results: list[tuple[int, int, str]] = []
        index = 0
        length = len(text)
        expect_command = True
        wrapper_pending = False
        while index < length:
            character = text[index]
            if character in " \t":
                index += 1
                continue
            if character in "\r\n":
                expect_command = True
                wrapper_pending = False
                index += 1
                continue
            if character in "()":
                expect_command = True
                wrapper_pending = False
                index += 1
                continue
            if character in "<>":
                index += 1
                continue
            if character in ";&|":
                if character in "&|" and index + 1 < length and text[index + 1] == character:
                    index += 2
                else:
                    index += 1
                expect_command = True
                wrapper_pending = False
                continue
            start = index
            quote: str | None = None
            while index < length:
                current = text[index]
                if quote is not None:
                    if current == quote:
                        quote = None
                    elif current == "\\" and quote == '"' and index + 1 < length:
                        index += 1
                    index += 1
                    continue
                if current in {"'", '"'}:
                    quote = current
                    index += 1
                    continue
                if current == "\\" and index + 1 < length:
                    index += 2
                    continue
                if current in " \t\r\n;&|<>()":
                    break
                index += 1
            end = index
            raw = text[start:end]
            if expect_command and raw:
                assignment = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=", raw)
                if assignment is not None:
                    continue
                if raw in {"env", "command", "exec", "builtin", "nohup", "time", "!", "sudo"}:
                    wrapper_pending = True
                    continue
                if wrapper_pending and raw.startswith("-"):
                    continue
                wrapper_pending = False
                results.append((start, end, raw))
                expect_command = False
        return results

    def _rewrite_relative_commands(
        self,
        command: str,
        *,
        shell: bool,
        cwd: str | None,
        context: str,
    ) -> str:
        if cwd is None:
            return command
        if not shell:
            if command.startswith("/"):
                return command
            resolved = Path(os.path.abspath(Path(cwd) / command))
            excluded = self.classify_path(str(resolved))
            if excluded is None:
                return command
            if excluded.kind == "executable" and excluded.basename is not None:
                return excluded.basename
            raise ExportError(
                f"Excluded package path is not allowed in non-shell command for {context}: "
                f"{command}"
            )
        command_ranges = self._shell_command_ranges(command)
        assignments: dict[tuple[int, int], tuple[str, int]] = {}
        for match in re.finditer(
            r"(?:^|[\s;])([A-Za-z_][A-Za-z0-9_]*)=",
            command,
        ):
            name = match.group(1)
            value_start = match.end()
            token_end = value_start
            quote: str | None = None
            while token_end < len(command):
                current = command[token_end]
                if quote is not None:
                    if current == quote:
                        quote = None
                    elif current == "\\" and quote == '"' and token_end + 1 < len(command):
                        token_end += 1
                    token_end += 1
                    continue
                if current in {"'", '"'}:
                    quote = current
                    token_end += 1
                    continue
                if current == "\\" and token_end + 1 < len(command):
                    token_end += 2
                    continue
                if current in " \t\r\n;&|<>":
                    break
                token_end += 1
            assignments[(value_start, token_end)] = (name, value_start)
        pattern = re.compile(
            r"(?<![A-Za-z0-9._/$-])"
            r"(?:\.{1,2}/[^\s'\"`;|&<>(){}\[\],=]+|[A-Za-z0-9._-]+/[A-Za-z0-9._/-]+)"
        )
        matches = list(pattern.finditer(command))
        if not matches:
            return command
        result = command
        for match in reversed(matches):
            start, end = match.span()
            token_text = match.group(0)
            resolved = Path(os.path.abspath(Path(cwd) / token_text))
            excluded = self.classify_path(str(resolved))
            if excluded is None:
                continue
            command_range = next(
                (
                    (range_start, range_end)
                    for range_start, range_end, _ in command_ranges
                    if range_start <= start and end <= range_end
                ),
                None,
            )
            if command_range is not None:
                raw = command[command_range[0] : command_range[1]]
                stripped = raw
                if (
                    len(stripped) >= 2
                    and stripped[0] == stripped[-1]
                    and stripped[0] in {"'", '"'}
                ):
                    stripped = stripped[1:-1]
                if stripped != token_text:
                    raise ExportError(
                        f"Unsafe excluded executable in command for {context}: {raw}"
                    )
                if excluded.kind != "executable" or excluded.basename is None:
                    raise ExportError(
                        f"Excluded package command is not executable in {context}: "
                        f"{resolved}"
                    )
                result = result[:start] + excluded.basename + result[end:]
                continue
            assignment = next(
                (
                    value
                    for (assignment_start, assignment_end), value in assignments.items()
                    if assignment_start <= start and end <= assignment_end
                ),
                None,
            )
            if assignment is not None:
                name, _ = assignment
                if is_path_list_variable(name):
                    result = _remove_text_element(result, start, end)
                    continue
            if excluded.kind == "executable" and excluded.basename is not None:
                result = (
                    result[:start]
                    + external_executable_placeholder(excluded.basename)
                    + result[end:]
                )
                continue
            raise ExportError(
                f"Non-executable excluded package reference is not allowed in {context}: "
                f"{resolved}"
            )
        return result

    def rewrite_command(
        self,
        command: str,
        *,
        shell: bool,
        context: str,
        cwd: str | None = None,
    ) -> str:
        if not self._root_texts:
            return command
        occurrences = self._scan(command)
        if not occurrences:
            result = self._rewrite_relative_commands(
                command, shell=shell, cwd=cwd, context=context
            )
            self._ensure_clean(result, context)
            return result
        if not shell:
            if len(occurrences) == 1:
                occurrence = occurrences[0]
                if occurrence.start == 0 and occurrence.end == len(command):
                    excluded = occurrence.excluded
                    if excluded.kind == "executable" and excluded.basename:
                        result = excluded.basename
                        self._ensure_clean(result, context)
                        return result
                    raise ExportError(
                        f"Excluded package executable path is not executable in {context}: "
                        f"{occurrence.path_text}"
                    )
            raise ExportError(
                f"Excluded package path is not allowed in non-shell command for {context}: "
                f"{command}"
            )
        result = self._rewrite_shell_absolute(command, occurrences, context)
        result = self._rewrite_relative_commands(
            result, shell=True, cwd=cwd, context=context
        )
        self._ensure_clean(result, context)
        return result

    def _rewrite_shell_absolute(
        self,
        command: str,
        occurrences: list[PathOccurrence],
        context: str,
    ) -> str:
        command_ranges = self._shell_command_ranges(command)
        command_positions = {(start, end) for start, end, _ in command_ranges}
        assignments: dict[tuple[int, int], tuple[str, int]] = {}
        for match in re.finditer(
            r"(?:^|[\s;])([A-Za-z_][A-Za-z0-9_]*)=",
            command,
        ):
            name = match.group(1)
            value_start = match.end()
            token_end = value_start
            quote: str | None = None
            while token_end < len(command):
                current = command[token_end]
                if quote is not None:
                    if current == quote:
                        quote = None
                    elif current == "\\" and quote == '"' and token_end + 1 < len(command):
                        token_end += 1
                    token_end += 1
                    continue
                if current in {"'", '"'}:
                    quote = current
                    token_end += 1
                    continue
                if current == "\\" and token_end + 1 < len(command):
                    token_end += 2
                    continue
                if current in " \t\r\n;&|<>":
                    break
                token_end += 1
            assignments[(value_start, token_end)] = (name, value_start)
        result = command
        for occurrence in reversed(occurrences):
            containing_range: tuple[int, int] | None = None
            for start, end, _ in command_ranges:
                if start <= occurrence.start < end:
                    containing_range = (start, end)
                    break
            if containing_range is not None and containing_range in command_positions:
                raw = command[containing_range[0] : containing_range[1]]
                stripped = raw
                if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in "'\"":
                    stripped = stripped[1:-1]
                if stripped != occurrence.path_text:
                    raise ExportError(
                        f"Unsafe excluded executable in command for {context}: {raw}"
                    )
                excluded = occurrence.excluded
                if excluded.kind != "executable" or excluded.basename is None:
                    raise ExportError(
                        f"Excluded package command is not executable in {context}: "
                        f"{occurrence.path_text}"
                    )
                result = (
                    result[: occurrence.start]
                    + excluded.basename
                    + result[occurrence.end :]
                )
                continue
            assignment_match: tuple[str, int] | None = None
            for (start, end), value in assignments.items():
                if start <= occurrence.start < end:
                    assignment_match = value
                    break
            if assignment_match is not None:
                name, value_start = assignment_match
                if is_path_list_variable(name):
                    result = _remove_text_element(
                        result, occurrence.start, occurrence.end
                    )
                    continue
            excluded = occurrence.excluded
            if excluded.kind == "executable" and excluded.basename is not None:
                result = (
                    result[: occurrence.start]
                    + external_executable_placeholder(excluded.basename)
                    + result[occurrence.end :]
                )
                continue
            raise ExportError(
                f"Non-executable excluded package reference is not allowed in {context}: "
                f"{occurrence.path_text}"
            )
        self._ensure_clean(result, context)
        return result

    def rewrite_environment_value(self, name: str, value: str, context: str) -> str:
        if not self._root_texts:
            return value
        if is_path_list_variable(name):
            result = self.remove_from_path_list(value)
            self._ensure_clean(result, context)
            return result
        return self._rewrite_generic_text(value, context)

    def rewrite_file_operation(
        self,
        operation: FileOperation,
        context: str,
    ) -> FileOperation:
        if not self._root_texts:
            return operation
        parameters: dict[str, Any] = {}
        for name, value in operation.parameters.items():
            if isinstance(value, str):
                if name in {"content_hex", "patch_content_hex"}:
                    if operation.api == "pathlib.write_bytes" and name == "content_hex":
                        try:
                            raw = bytes.fromhex(value)
                        except ValueError:
                            parameters[name] = value
                        else:
                            self.ensure_clean_binary(
                                raw,
                                f"binary file operation {operation.operation_id}",
                            )
                            parameters[name] = value
                        continue
                    try:
                        decoded = bytes.fromhex(value).decode("utf-8")
                    except (ValueError, UnicodeDecodeError):
                        parameters[name] = value
                    else:
                        rewritten = self._rewrite_generic_text(
                            decoded, f"{context} {name}"
                        )
                        parameters[name] = rewritten.encode("utf-8").hex()
                elif name in {"path", "src", "dst", "target", "file_path", "folder", "root", "filename", "destination", "pc_file", "patch_file"}:
                    if self.contains_path(value):
                        raise ExportError(
                            f"Excluded package path is not allowed in file operation "
                            f"{operation.operation_id} parameter {name}: {value}"
                        )
                    parameters[name] = value
                else:
                    parameters[name] = self._rewrite_generic_text(
                        value, f"{context} {name}"
                    )
            elif isinstance(value, list):
                rewritten_list: list[Any] = []
                for item in value:
                    if isinstance(item, str):
                        rewritten_list.append(
                            self._rewrite_generic_text(item, f"{context} {name}")
                        )
                    else:
                        rewritten_list.append(item)
                parameters[name] = rewritten_list
            else:
                parameters[name] = value
        rewritten_operation = replace(operation, parameters=parameters)
        for name, value in rewritten_operation.parameters.items():
            if isinstance(value, str):
                if name in {"content_hex", "patch_content_hex"}:
                    try:
                        decoded = bytes.fromhex(value).decode("utf-8")
                    except (ValueError, UnicodeDecodeError):
                        continue
                    self._ensure_clean(decoded, f"{context} {name}")
                else:
                    self._ensure_clean(value, f"{context} {name}")
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, str):
                        self._ensure_clean(item, f"{context} {name}")
        return rewritten_operation

    def ensure_clean_operation(self, operation: Any, context: str) -> None:
        if not self._root_texts:
            return
        if hasattr(operation, "command"):
            self._ensure_clean(operation.command, f"{context} command")
            self._ensure_clean(operation.cwd, f"{context} cwd")
            for name, value in operation.environment.items():
                self._ensure_clean(value, f"{context} environment {name}")
            return
        for name, value in operation.parameters.items():
            if isinstance(value, str):
                if name in {"content_hex", "patch_content_hex"}:
                    try:
                        decoded = bytes.fromhex(value).decode("utf-8")
                    except (ValueError, UnicodeDecodeError):
                        continue
                    self._ensure_clean(decoded, f"{context} {name}")
                else:
                    self._ensure_clean(value, f"{context} {name}")
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, str):
                        self._ensure_clean(item, f"{context} {name}")

    def ensure_clean_bytes(self, data: bytes, context: str) -> None:
        if not self._root_texts:
            return
        encoding = "utf-8"
        for root_text in self._root_texts:
            encoded = root_text.encode(encoding, errors="ignore")
            if encoded and _bytes_contains_path(data, encoded):
                raise ExportError(
                    f"Generated binary file contains excluded package path in {context}: "
                    f"{root_text}"
                )

    def ensure_clean_binary(self, data: bytes, context: str) -> None:
        if not self._root_texts:
            return
        for root_text in self._root_texts:
            encoded = root_text.encode("utf-8", errors="ignore")
            if encoded and encoded in data:
                raise ExportError(
                    f"Binary file contains excluded package path in {context}: {root_text}"
                )


def _bytes_contains_path(data: bytes, path: bytes) -> bool:
    delimiters = b"/ \t\r\n'\"`;|&<>()[]{},:\0"
    start = 0
    while True:
        index = data.find(path, start)
        if index < 0:
            return False
        end = index + len(path)
        if end == len(data) or data[end] in delimiters:
            return True
        start = index + 1


def build_external_tool_exclusions(
    configured_names: list[str],
    nodes: dict[str, NodeContext],
    package_aliases: dict[str, tuple[Path, ...]],
    platform: PlatformAdapter,
) -> ExternalToolExclusions:
    names = set(BUILTIN_EXCLUDED_TOOLS)
    names.update(configured_names)
    excluded_node_ids: set[str] = set()
    tools: list[ExcludedTool] = []
    for node_id, node in nodes.items():
        if node.context != "build":
            continue
        name = package_name(node.reference)
        if name not in names:
            continue
        roots: list[ExcludedRoot] = []
        seen: set[Path] = set()
        raw_paths: list[Path] = []
        if node.package_folder is not None:
            raw_paths.append(Path(node.package_folder))
        for alias in package_aliases.get(node_id, ()):
            raw_paths.append(Path(alias))
        for raw_path in raw_paths:
            absolute = Path(os.path.abspath(raw_path))
            canonical = platform.canonical_path(absolute)
            if canonical in seen and absolute.as_posix() in {
                root.text for root in roots
            }:
                continue
            seen.add(canonical)
            roots.append(
                ExcludedRoot(
                    path=absolute,
                    text=absolute.as_posix(),
                    canonical=canonical,
                )
            )
        excluded_node_ids.add(node_id)
        if not roots:
            continue
        tools.append(ExcludedTool(node_id=node_id, name=name, roots=tuple(roots)))
    return ExternalToolExclusions(
        excluded_node_ids=frozenset(excluded_node_ids),
        tools=tuple(tools),
        platform=platform,
    )
