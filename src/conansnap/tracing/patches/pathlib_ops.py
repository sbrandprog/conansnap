import inspect
import locale
from typing import Any

from conansnap.model.file_ops import (
    bytes_to_hex,
    encode_text_bytes,
)
from conansnap.tracing.patches.common import (
    install_on_object,
    normalize_path,
)


def _encoding(value: Any) -> str | None:
    if value is None:
        return locale.getencoding()
    if isinstance(value, str):
        return value
    return None


def _build_write_text(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["self"])
    data = bound.arguments["data"]
    encoding = _encoding(bound.arguments["encoding"])
    errors_value = bound.arguments["errors"]
    errors = "strict" if errors_value is None else errors_value
    newline = bound.arguments["newline"]
    if path is None or not isinstance(data, str) or encoding is None:
        return None
    if not isinstance(errors, str):
        return None
    if newline is not None and not isinstance(newline, str):
        return None
    try:
        payload = encode_text_bytes(data, encoding, errors, newline)
    except (LookupError, UnicodeError):
        return None
    return {
        "path": path,
        "content": data,
        "content_hex": bytes_to_hex(payload),
        "encoding": encoding,
        "errors": errors,
        "newline": newline,
    }


def _build_write_bytes(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["self"])
    data = bound.arguments["data"]
    if path is None or not isinstance(data, (bytes, bytearray, memoryview)):
        return None
    return {"path": path, "content_hex": bytes_to_hex(bytes(data))}


def _build_touch(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["self"])
    mode = bound.arguments["mode"]
    exist_ok = bound.arguments["exist_ok"]
    if path is None or type(mode) is not int or type(exist_ok) is not bool:
        return None
    return {"path": path, "mode": mode, "exist_ok": exist_ok}


def _build_mkdir(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["self"])
    mode = bound.arguments["mode"]
    parents = bound.arguments["parents"]
    exist_ok = bound.arguments["exist_ok"]
    if (
        path is None
        or type(mode) is not int
        or type(parents) is not bool
        or type(exist_ok) is not bool
    ):
        return None
    return {"path": path, "mode": mode, "parents": parents, "exist_ok": exist_ok}


def _build_two_path(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["self"])
    target = normalize_path(bound.arguments["target"])
    if path is None or target is None:
        return None
    return {"path": path, "target": target}


def _build_unlink(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["self"])
    missing_ok = bound.arguments["missing_ok"]
    if path is None or type(missing_ok) is not bool:
        return None
    return {"path": path, "missing_ok": missing_ok}


def _build_rmdir(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["self"])
    if path is None:
        return None
    return {"path": path}


def install_pathlib_patches() -> None:
    import pathlib

    install_on_object(pathlib.Path, "write_text", "pathlib.write_text", _build_write_text)
    install_on_object(pathlib.Path, "write_bytes", "pathlib.write_bytes", _build_write_bytes)
    install_on_object(pathlib.Path, "touch", "pathlib.touch", _build_touch)
    install_on_object(pathlib.Path, "mkdir", "pathlib.mkdir", _build_mkdir)
    install_on_object(pathlib.Path, "rename", "pathlib.rename", _build_two_path)
    install_on_object(pathlib.Path, "replace", "pathlib.replace", _build_two_path)
    install_on_object(pathlib.Path, "unlink", "pathlib.unlink", _build_unlink)
    install_on_object(pathlib.Path, "rmdir", "pathlib.rmdir", _build_rmdir)
