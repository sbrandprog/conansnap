import os
import re
from typing import Protocol


class PathMatcher(Protocol):
    def matches(self, relative_path: str) -> bool:
        pass


def _normalize_path(path: str) -> str:
    normalized = path.replace("\\", "/") if os.sep == "\\" else path
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _translate_character_class(pattern: str, index: int) -> tuple[str, int]:
    length = len(pattern)
    end = index + 1
    if end < length and pattern[end] in {"!", "^"}:
        end += 1
    if end < length and pattern[end] == "]":
        end += 1
    while end < length and pattern[end] != "]":
        end += 1
    if end >= length:
        return re.escape("["), index + 1
    body = pattern[index + 1 : end]
    negated = body.startswith(("!", "^"))
    if negated:
        body = body[1:]
    escaped = (
        body.replace("\\", "\\\\")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("^", "\\^")
    )
    if negated:
        return f"[^{escaped}/]", end + 1
    return f"(?!/)[{escaped}]", end + 1


def _translate_glob(pattern: str) -> str:
    result: list[str] = []
    index = 0
    length = len(pattern)
    while index < length:
        character = pattern[index]
        if character == "*":
            run_end = index
            while run_end < length and pattern[run_end] == "*":
                run_end += 1
            count = run_end - index
            previous_is_boundary = index == 0 or pattern[index - 1] == "/"
            next_is_boundary = run_end == length or pattern[run_end] == "/"
            if count == 2 and previous_is_boundary and next_is_boundary:
                if run_end < length and pattern[run_end] == "/":
                    result.append("(?:.*/)?")
                    index = run_end + 1
                else:
                    result.append(".*")
                    index = run_end
                continue
            result.append("[^/]*")
            index = run_end
            continue
        if character == "?":
            result.append("[^/]")
        elif character == "[":
            translated, index = _translate_character_class(pattern, index)
            result.append(translated)
            continue
        else:
            result.append(re.escape(character))
        index += 1
    return "".join(result)


class GlobMatcher:
    def __init__(self, pattern: str) -> None:
        self.pattern = pattern
        normalized = _normalize_path(pattern)
        try:
            self._regex = re.compile("^" + _translate_glob(normalized) + "$")
        except re.error as exc:
            raise ValueError(f"Invalid glob pattern {pattern!r}: {exc}") from exc

    def matches(self, relative_path: str) -> bool:
        return self._regex.match(_normalize_path(relative_path)) is not None


class RegexMatcher:
    def __init__(self, pattern: str) -> None:
        self.pattern = pattern
        try:
            self._regex = re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"Invalid regular expression {pattern!r}: {exc}") from exc

    def matches(self, relative_path: str) -> bool:
        return self._regex.search(_normalize_path(relative_path)) is not None
