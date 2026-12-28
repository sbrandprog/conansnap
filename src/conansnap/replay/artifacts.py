import shlex
from pathlib import Path

from conansnap.errors import ExportError
from conansnap.model.capture import RawCapture
from conansnap.model.file_ops import FileOperation
from conansnap.model.trace import CommandOperation

_SHELL_SEPARATORS = {"&&", "||", ";", "|", "&", "then", "do", "else", "elif"}


def _tokens(command: str) -> list[str]:
    try:
        return shlex.split(command, posix=True)
    except ValueError:
        return []


def _executable(token: str, name: str) -> bool:
    return Path(token).name in {name, f"{name}.exe"}


def _command_starts(tokens: list[str]) -> list[int]:
    starts = [0] if tokens else []
    starts.extend(
        index + 1 for index, token in enumerate(tokens[:-1]) if token in _SHELL_SEPARATORS
    )
    return starts


def _cmake_mode(tokens: list[str], start: int) -> str | None:
    if start >= len(tokens) or not _executable(tokens[start], "cmake"):
        return None
    arguments = tokens[start + 1 :]
    if "-E" in arguments or "-P" in arguments or "--version" in arguments:
        return "other"
    if "--install" in arguments:
        return "install"
    if "--build" not in arguments:
        return "configure"
    for index, token in enumerate(arguments):
        if token != "--target" and not token.startswith("--target="):
            continue
        if token == "--target":
            targets = arguments[index + 1 :]
            for target in targets:
                if target.startswith("-") or target in _SHELL_SEPARATORS:
                    break
                if target == "package":
                    return "cpack"
                if target == "install":
                    return "install"
        else:
            target = token.split("=", 1)[1]
            if target == "package":
                return "cpack"
            if target == "install":
                return "install"
    return "build"


def command_kind(operation: CommandOperation) -> str:
    if not operation.shell:
        return "cpack" if _executable(operation.command, "cpack") else "other"
    tokens = _tokens(operation.command)
    for start in _command_starts(tokens):
        if start < len(tokens) and _executable(tokens[start], "cpack"):
            return "cpack"
        mode = _cmake_mode(tokens, start)
        if mode == "cpack":
            return "cpack"
    for start in _command_starts(tokens):
        mode = _cmake_mode(tokens, start)
        if mode in {"install", "configure"}:
            return mode
    return "other"


def validate_cpack_results(capture: RawCapture) -> None:
    for operation in capture.operations:
        if isinstance(operation, FileOperation):
            continue
        if (
            operation.node.consumer
            and command_kind(operation) == "cpack"
            and operation.return_code != 0
        ):
            raise ExportError(
                f"Mandatory CPack command failed during capture "
                f"({operation.operation_id}, code {operation.return_code}): {operation.command}"
            )
