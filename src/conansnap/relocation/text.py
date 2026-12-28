from dataclasses import dataclass

from conansnap.relocation.roots import RootDefinition, RootRegistry


@dataclass(frozen=True)
class RootMatch:
    root: RootDefinition
    length: int


def _next_semantic_character(text: str, index: int) -> str:
    if index >= len(text):
        return ""
    if text[index] == "\\" and index + 1 < len(text):
        return text[index + 1]
    return text[index]


def _has_component_boundary(text: str, index: int) -> bool:
    following = _next_semantic_character(text, index)
    if not following:
        return True
    return not (following.isalnum() or following in "._-")


def _match_root(
    text: str,
    index: int,
    roots: tuple[RootDefinition, ...],
    escaped: bool,
) -> RootMatch | None:
    for root in roots:
        variants = [root.text_root]
        if escaped:
            escaped_root = _escape_shell_unquoted(root.text_root)
            if escaped_root != root.text_root:
                variants.insert(0, escaped_root)
        for variant in variants:
            end = index + len(variant)
            if text.startswith(variant, index) and _has_component_boundary(text, end):
                return RootMatch(root, len(variant))
    return None


def _escape_shell_unquoted(value: str) -> str:
    unsafe = set(" \t\n\\$`'\";&|<>()[]{}*?!#~")
    return "".join(f"\\{character}" if character in unsafe else character for character in value)


def relocate_plain_text(text: str, registry: RootRegistry) -> str:
    roots = registry.roots
    output: list[str] = []
    cursor = 0
    index = 0
    while index < len(text):
        match = _match_root(text, index, roots, escaped=False)
        if match is None:
            index += 1
            continue
        output.append(text[cursor:index])
        output.append(match.root.placeholder)
        index += match.length
        cursor = index
    output.append(text[cursor:])
    return "".join(output)


def relocate_shell_text(text: str, registry: RootRegistry) -> str:
    roots = registry.roots
    output: list[str] = []
    cursor = 0
    index = 0
    mode = "unquoted"
    while index < len(text):
        match = _match_root(text, index, roots, escaped=mode == "unquoted")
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
