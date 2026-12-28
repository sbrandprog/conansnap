from dataclasses import dataclass

from conansnap.relocation.roots import RootDefinition, RootRegistry


@dataclass(frozen=True)
class RootMatch:
    root: RootDefinition
    length: int


_COMPONENT_DELIMITERS = frozenset("/ \t\r\n'\"`;|&<>()[]{},:")


def _has_component_boundary(text: str, index: int) -> bool:
    if index >= len(text):
        return True
    if text[index] == "\\":
        return index + 1 < len(text) and text[index + 1] == "/"
    return text[index] in _COMPONENT_DELIMITERS


def _escape_shell_unquoted(value: str) -> str:
    unsafe = set(" \t\n\\$`'\";&|<>()[]{}*?!#~")
    return "".join(f"\\{character}" if character in unsafe else character for character in value)


def _escape_shell_double(value: str) -> str:
    return "".join(f"\\{character}" if character in '\\$`"' else character for character in value)


def _escape_cmake(value: str, double: bool) -> str:
    unsafe = {"\\", '"', ";", "$"}
    if not double:
        unsafe.update({" ", "\t", "\n", "\r", "#", "(", ")"})
    return "".join(f"\\{character}" if character in unsafe else character for character in value)


def _variants(root: RootDefinition, mode: str | None) -> list[str]:
    variants = [root.text_root]
    escaped: list[str] = []
    if mode == "unquoted":
        escaped = [_escape_shell_unquoted(root.text_root)]
    elif mode == "double":
        escaped = [_escape_shell_double(root.text_root)]
    elif mode == "cmake-unquoted":
        escaped = [_escape_cmake(root.text_root, double=False)]
    elif mode == "cmake-double":
        escaped = [_escape_cmake(root.text_root, double=True)]
    for variant in reversed(escaped):
        if variant != root.text_root:
            variants.insert(0, variant)
    return variants


def _match_root(
    text: str,
    index: int,
    roots: tuple[RootDefinition, ...],
    mode: str | None,
) -> RootMatch | None:
    for root in roots:
        for variant in _variants(root, mode):
            end = index + len(variant)
            if text.startswith(variant, index) and _has_component_boundary(text, end):
                return RootMatch(root, len(variant))
    return None


_JSON_ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}


def _json_character(text: str, index: int) -> tuple[str, int] | None:
    if index >= len(text):
        return None
    if text[index] != "\\":
        return text[index], index + 1
    if index + 1 >= len(text):
        return None
    escape = text[index + 1]
    if escape in _JSON_ESCAPES:
        return _JSON_ESCAPES[escape], index + 2
    if escape != "u" or index + 6 > len(text):
        return None
    try:
        codepoint = int(text[index + 2 : index + 6], 16)
    except ValueError:
        return None
    end = index + 6
    if 0xD800 <= codepoint <= 0xDBFF and text.startswith("\\u", end) and end + 6 <= len(text):
        try:
            low = int(text[end + 2 : end + 6], 16)
        except ValueError:
            low = -1
        if 0xDC00 <= low <= 0xDFFF:
            codepoint = 0x10000 + ((codepoint - 0xD800) << 10) + low - 0xDC00
            end += 6
    return chr(codepoint), end


def _json_component_boundary(text: str, index: int) -> bool:
    if index >= len(text):
        return True
    decoded = _json_character(text, index)
    return decoded is not None and decoded[0] in _COMPONENT_DELIMITERS


def _match_json_root(
    text: str,
    index: int,
    roots: tuple[RootDefinition, ...],
) -> RootMatch | None:
    for root in roots:
        cursor = index
        for expected in root.text_root:
            decoded = _json_character(text, cursor)
            if decoded is None or decoded[0] != expected:
                break
            cursor = decoded[1]
        else:
            if _json_component_boundary(text, cursor):
                return RootMatch(root, cursor - index)
    return None


def relocate_plain_text(
    text: str,
    registry: RootRegistry,
    preferred_node_id: str | None = None,
) -> str:
    roots = registry.roots_for(preferred_node_id)
    output: list[str] = []
    cursor = 0
    index = 0
    while index < len(text):
        match = _match_root(text, index, roots, None)
        if match is None:
            index += 1
            continue
        output.append(text[cursor:index])
        output.append(match.root.placeholder)
        index += match.length
        cursor = index
    output.append(text[cursor:])
    return "".join(output)


def relocate_shell_text(
    text: str,
    registry: RootRegistry,
    preferred_node_id: str | None = None,
) -> str:
    roots = registry.roots_for(preferred_node_id)
    output: list[str] = []
    cursor = 0
    index = 0
    mode = "unquoted"
    while index < len(text):
        match = _match_root(text, index, roots, mode)
        if match is not None:
            output.append(text[cursor:index])
            placeholder = match.root.placeholder
            output.append(f'"{placeholder}"' if mode == "unquoted" else placeholder)
            index += match.length
            cursor = index
            continue

        character = text[index]
        if mode == "single":
            if character == "'":
                mode = "unquoted"
        elif mode == "double":
            if character == '"':
                mode = "unquoted"
            elif character == "\\" and index + 1 < len(text):
                index += 1
        elif character == "'":
            mode = "single"
        elif character == '"':
            mode = "double"
        elif character == "\\" and index + 1 < len(text):
            index += 1
        index += 1
    output.append(text[cursor:])
    return "".join(output)


def _bracket_open(text: str, index: int) -> tuple[int, int] | None:
    if index >= len(text) or text[index] != "[":
        return None
    cursor = index + 1
    while cursor < len(text) and text[cursor] == "=":
        cursor += 1
    if cursor < len(text) and text[cursor] == "[":
        return cursor + 1, cursor - index - 1
    return None


def _bracket_close(text: str, index: int, equals: int) -> int | None:
    if index >= len(text) or text[index] != "]":
        return None
    cursor = index + 1
    for _ in range(equals):
        if cursor >= len(text) or text[cursor] != "=":
            return None
        cursor += 1
    if cursor < len(text) and text[cursor] == "]":
        return cursor + 1
    return None


def relocate_cmake_text(
    text: str,
    registry: RootRegistry,
    preferred_node_id: str | None = None,
) -> str:
    roots = registry.roots_for(preferred_node_id)
    output: list[str] = []
    cursor = 0
    index = 0
    mode = "unquoted"
    bracket_equals = 0
    while index < len(text):
        match = (
            None
            if mode in {"comment", "bracket-comment"}
            else _match_root(text, index, roots, f"cmake-{mode}")
        )
        if match is not None:
            output.append(text[cursor:index])
            output.append(match.root.placeholder)
            index += match.length
            cursor = index
            continue

        character = text[index]
        if mode in {"bracket", "bracket-comment"}:
            closing = _bracket_close(text, index, bracket_equals)
            if closing is not None:
                index = closing - 1
                mode = "unquoted"
        elif mode == "comment":
            if character == "\n":
                mode = "unquoted"
        elif mode == "double":
            if character == '"':
                mode = "unquoted"
            elif character == "\\" and index + 1 < len(text):
                index += 1
        elif character == "#":
            opening = _bracket_open(text, index + 1)
            if opening is None:
                mode = "comment"
            else:
                index = opening[0] - 1
                bracket_equals = opening[1]
                mode = "bracket-comment"
        else:
            opening = _bracket_open(text, index)
            if opening is not None:
                index = opening[0] - 1
                bracket_equals = opening[1]
                mode = "bracket"
            elif character == '"':
                mode = "double"
            elif character == "\\" and index + 1 < len(text):
                index += 1
        index += 1
    output.append(text[cursor:])
    return "".join(output)


def relocate_json_text(
    text: str,
    registry: RootRegistry,
    preferred_node_id: str | None = None,
) -> str:
    roots = registry.roots_for(preferred_node_id)
    output: list[str] = []
    cursor = 0
    index = 0
    in_string = False
    while index < len(text):
        match = _match_json_root(text, index, roots) if in_string else None
        if match is not None:
            output.append(text[cursor:index])
            output.append(match.root.placeholder)
            index += match.length
            cursor = index
            continue

        character = text[index]
        if in_string and character == "\\" and index + 1 < len(text):
            index += 1
        elif character == '"':
            in_string = not in_string
        index += 1
    output.append(text[cursor:])
    return "".join(output)
