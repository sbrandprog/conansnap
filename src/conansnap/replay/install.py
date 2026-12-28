import re
import shlex
from pathlib import Path

from conansnap.errors import ExportError
from conansnap.model.trace import CommandOperation
from conansnap.relocation.placeholders import snapshot_placeholder

INSTALL_ROOT_ID = "out-install"
INSTALL_PREFIX = f'"{snapshot_placeholder(INSTALL_ROOT_ID)}"'
_COMPOUND_COMMAND_TOKENS = {"&&", "||", ";", "|", "&", ">", ">>", "<"}


def _tokens(command: str) -> list[str]:
    try:
        return shlex.split(command, posix=True)
    except ValueError as exc:
        raise ExportError(
            f"Cannot process CMake command for install relocation: {command}"
        ) from exc


def _path_argument(tokens: list[str], option: str) -> str | None:
    for index, token in enumerate(tokens):
        if token == option and index + 1 < len(tokens):
            return tokens[index + 1]
        if option == "-B" and token.startswith("-B") and len(token) > 2:
            return token[2:]
    return None


def _resolved(path_value: str | None, operation: CommandOperation) -> Path:
    if path_value is None or path_value == ".":
        return Path(operation.cwd)
    path = Path(path_value)
    return path if path.is_absolute() else Path(operation.cwd) / path


def cmake_build_root(operation: CommandOperation, kind: str) -> Path:
    tokens = _tokens(operation.command)
    if kind == "install":
        if "--install" in tokens:
            value = _path_argument(tokens, "--install")
        else:
            value = _path_argument(tokens, "--build")
        return _resolved(value, operation)
    if kind == "configure":
        return _resolved(_path_argument(tokens, "-B"), operation)
    raise ExportError(f"Unsupported CMake operation for build root analysis: {kind}")


def append_install_prefix(command: str) -> str:
    if _COMPOUND_COMMAND_TOKENS.intersection(_tokens(command)):
        raise ExportError(
            "Cannot safely add CMAKE_INSTALL_PREFIX to a compound CMake configure command: "
            f"{command}"
        )
    return f"{command} -DCMAKE_INSTALL_PREFIX={INSTALL_PREFIX}"


def relocate_install_prefix(command: str) -> str:
    separate = re.compile(r"--prefix\s+(?:\"[^\"]*\"|'[^']*'|[^\s]+)")
    attached = re.compile(r"--prefix=(?:\"[^\"]*\"|'[^']*'|[^\s]+)")
    command = separate.sub(f"--prefix {INSTALL_PREFIX}", command)
    return attached.sub(f"--prefix={INSTALL_PREFIX}", command)
