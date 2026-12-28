import inspect
import os
from functools import wraps
from typing import Any, cast

from conansnap.tracing.patches.common import (
    install_on_object,
    normalize_path,
    record_file_operation,
)
from conansnap.tracing.state import get_tracing_state


def _path(bound: inspect.BoundArguments, name: str = "path") -> str | None:
    return normalize_path(bound.arguments[name])


def _no_dir_fd(bound: inspect.BoundArguments, names: tuple[str, ...] = ("dir_fd",)) -> bool:
    return all(bound.arguments.get(name) is None for name in names)


def _build_remove(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    if not _no_dir_fd(bound):
        return None
    path = _path(bound)
    return None if path is None else {"path": path}


def _build_rename(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    if not _no_dir_fd(bound, ("src_dir_fd", "dst_dir_fd")):
        return None
    src = normalize_path(bound.arguments["src"])
    dst = normalize_path(bound.arguments["dst"])
    if src is None or dst is None:
        return None
    return {"src": src, "dst": dst}


def _build_mkdir(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    if not _no_dir_fd(bound):
        return None
    path = _path(bound)
    mode = bound.arguments["mode"]
    if path is None or type(mode) is not int:
        return None
    return {"path": path, "mode": mode}


def _build_makedirs(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = _path(bound, "name")
    mode = bound.arguments["mode"]
    exist_ok = bound.arguments["exist_ok"]
    if path is None or type(mode) is not int or type(exist_ok) is not bool:
        return None
    return {"path": path, "mode": mode, "exist_ok": exist_ok}


def _build_removedirs(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = _path(bound, "name")
    return None if path is None else {"path": path}


def _build_chmod(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    if not _no_dir_fd(bound):
        return None
    path = _path(bound)
    mode = bound.arguments["mode"]
    follow = bound.arguments["follow_symlinks"]
    if path is None or type(mode) is not int or type(follow) is not bool:
        return None
    return {"path": path, "mode": mode, "follow_symlinks": follow}


def _build_chown(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    if not _no_dir_fd(bound):
        return None
    path = _path(bound)
    uid = bound.arguments["uid"]
    gid = bound.arguments["gid"]
    follow = bound.arguments["follow_symlinks"]
    if (
        path is None
        or type(uid) is not int
        or type(gid) is not int
        or type(follow) is not bool
    ):
        return None
    return {"path": path, "uid": uid, "gid": gid, "follow_symlinks": follow}


def _build_truncate(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = _path(bound)
    length = bound.arguments["length"]
    if path is None or type(length) is not int:
        return None
    return {"path": path, "length": length}


_UNSET = object()


def wrap_os_utime(original: Any) -> Any:
    @wraps(original)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        state = get_tracing_state()
        if state is None or not state.begin_operation():
            return original(*args, **kwargs)
        try:
            cwd = os.path.abspath(os.getcwd())
            result = original(*args, **kwargs)
            path = args[0] if args else kwargs.get("path")
            times = args[1] if len(args) > 1 else kwargs.get("times", _UNSET)
            ns = kwargs.get("ns", _UNSET)
            dir_fd = kwargs.get("dir_fd")
            follow_symlinks = kwargs.get("follow_symlinks", True)
            normalized_path = normalize_path(path)
            if dir_fd is not None or normalized_path is None:
                return result
            atime_ns: int | None = None
            mtime_ns: int | None = None
            if ns is not _UNSET:
                if not isinstance(ns, tuple) or len(ns) != 2:
                    return result
                if type(ns[0]) is not int or type(ns[1]) is not int:
                    return result
                atime_ns, mtime_ns = ns[0], ns[1]
            elif times is not _UNSET and times is not None:
                if not isinstance(times, tuple) or len(times) != 2:
                    return result
                if not all(type(item) in {int, float} for item in times):
                    return result
                atime_ns = int(round(float(times[0]) * 1_000_000_000))
                mtime_ns = int(round(float(times[1]) * 1_000_000_000))
            if type(follow_symlinks) is not bool:
                return result
            record_file_operation(
                state,
                "os.utime",
                cwd,
                {
                    "path": normalized_path,
                    "atime_ns": atime_ns,
                    "mtime_ns": mtime_ns,
                    "follow_symlinks": follow_symlinks,
                },
            )
            return result
        finally:
            state.end_operation()

    cast(Any, wrapped).__conansnap_patch__ = True
    cast(Any, wrapped).__conansnap_original__ = original
    return wrapped


def install_os_patches() -> None:
    install_on_object(os, "remove", "os.remove", _build_remove)
    install_on_object(os, "unlink", "os.unlink", _build_remove)
    install_on_object(os, "rename", "os.rename", _build_rename)
    install_on_object(os, "replace", "os.replace", _build_rename)
    install_on_object(os, "mkdir", "os.mkdir", _build_mkdir)
    install_on_object(os, "makedirs", "os.makedirs", _build_makedirs)
    install_on_object(os, "rmdir", "os.rmdir", _build_remove)
    install_on_object(os, "removedirs", "os.removedirs", _build_removedirs)
    install_on_object(os, "chmod", "os.chmod", _build_chmod)
    if hasattr(os, "chown"):
        install_on_object(os, "chown", "os.chown", _build_chown)
    install_on_object(os, "truncate", "os.truncate", _build_truncate)
    original_utime = os.utime
    if not getattr(original_utime, "__conansnap_patch__", False):
        os.utime = wrap_os_utime(original_utime)
