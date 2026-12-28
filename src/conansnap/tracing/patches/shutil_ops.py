import inspect
import shutil
from collections.abc import Callable
from typing import Any

from conansnap.tracing.patches.common import (
    install_on_object,
    normalize_path,
    unwrap_original,
)


def _build_copy(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    src = normalize_path(bound.arguments["src"])
    dst = normalize_path(bound.arguments["dst"])
    follow = bound.arguments["follow_symlinks"]
    if src is None or dst is None or type(follow) is not bool:
        return None
    return {"src": src, "dst": dst, "follow_symlinks": follow}


def _copy_function_builder(
    allowed: dict[Any, str],
) -> Callable[[inspect.BoundArguments], dict[str, Any] | None]:
    def build(bound: inspect.BoundArguments) -> dict[str, Any] | None:
        src = normalize_path(bound.arguments["src"])
        dst = normalize_path(bound.arguments["dst"])
        if src is None or dst is None:
            return None
        function = bound.arguments.get("copy_function")
        function_name = allowed.get(unwrap_original(function))
        if function_name is None:
            return None
        return {"src": src, "dst": dst, "copy_function": function_name}

    return build


def _copytree_builder(
    allowed: dict[Any, str],
) -> Callable[[inspect.BoundArguments], dict[str, Any] | None]:
    def build(bound: inspect.BoundArguments) -> dict[str, Any] | None:
        src = normalize_path(bound.arguments["src"])
        dst = normalize_path(bound.arguments["dst"])
        symlinks = bound.arguments["symlinks"]
        ignore = bound.arguments["ignore"]
        copy_function = bound.arguments["copy_function"]
        ignore_dangling = bound.arguments["ignore_dangling_symlinks"]
        dirs_exist_ok = bound.arguments["dirs_exist_ok"]
        if (
            src is None
            or dst is None
            or ignore is not None
            or type(symlinks) is not bool
            or type(ignore_dangling) is not bool
            or type(dirs_exist_ok) is not bool
        ):
            return None
        function_name = allowed.get(unwrap_original(copy_function))
        if function_name is None:
            return None
        return {
            "src": src,
            "dst": dst,
            "symlinks": symlinks,
            "ignore_dangling_symlinks": ignore_dangling,
            "dirs_exist_ok": dirs_exist_ok,
            "copy_function": function_name,
        }

    return build


def _build_rmtree(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["path"])
    ignore_errors = bound.arguments["ignore_errors"]
    if (
        path is None
        or type(ignore_errors) is not bool
        or bound.arguments.get("onerror") is not None
        or bound.arguments.get("onexc") is not None
        or bound.arguments.get("dir_fd") is not None
    ):
        return None
    return {"path": path, "ignore_errors": ignore_errors}


def _build_chown(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["path"])
    user = bound.arguments["user"]
    group = bound.arguments["group"]
    if path is None:
        return None
    for value in (user, group):
        if value is not None and not isinstance(value, str) and type(value) is not int:
            return None
    return {"path": path, "user": user, "group": group}


def install_shutil_patches() -> None:
    allowed = {
        unwrap_original(shutil.copy2): "copy2",
        unwrap_original(shutil.copy): "copy",
        unwrap_original(shutil.copyfile): "copyfile",
    }
    install_on_object(shutil, "copy", "shutil.copy", _build_copy)
    install_on_object(shutil, "copy2", "shutil.copy2", _build_copy)
    install_on_object(shutil, "copyfile", "shutil.copyfile", _build_copy)
    install_on_object(shutil, "copytree", "shutil.copytree", _copytree_builder(allowed))
    install_on_object(shutil, "copymode", "shutil.copymode", _build_copy)
    install_on_object(shutil, "copystat", "shutil.copystat", _build_copy)
    install_on_object(shutil, "move", "shutil.move", _copy_function_builder(allowed))
    install_on_object(shutil, "rmtree", "shutil.rmtree", _build_rmtree)
    if hasattr(shutil, "chown"):
        install_on_object(shutil, "chown", "shutil.chown", _build_chown)
