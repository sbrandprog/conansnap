import importlib
import inspect
import locale
import os
from typing import Any

from conansnap.model.file_ops import bytes_to_hex
from conansnap.tracing.patches.common import (
    normalize_excludes,
    normalize_path,
    normalize_string_list,
    wrap_function,
)


def _build_copy(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    patterns = normalize_string_list(bound.arguments["pattern"])
    src = normalize_path(bound.arguments["src"])
    dst = normalize_path(bound.arguments["dst"])
    excludes = normalize_excludes(bound.arguments["excludes"])
    keep_path = bound.arguments["keep_path"]
    ignore_case = bound.arguments["ignore_case"]
    overwrite_equal = bound.arguments["overwrite_equal"]
    if (
        patterns is None
        or src is None
        or dst is None
        or excludes is None
        or type(keep_path) is not bool
        or type(ignore_case) is not bool
        or type(overwrite_equal) is not bool
    ):
        return None
    return {
        "pattern": patterns,
        "src": src,
        "dst": dst,
        "keep_path": keep_path,
        "excludes": excludes,
        "ignore_case": ignore_case,
        "overwrite_equal": overwrite_equal,
    }


def _encoding(value: Any) -> str | None:
    if value is None:
        return locale.getencoding()
    if isinstance(value, str):
        return value
    return None


def _build_save(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    path = normalize_path(bound.arguments["path"])
    content = bound.arguments["content"]
    append = bound.arguments["append"]
    encoding = _encoding(bound.arguments["encoding"])
    if (
        path is None
        or not isinstance(content, str)
        or type(append) is not bool
        or encoding is None
    ):
        return None
    try:
        payload = content.encode(encoding)
    except (LookupError, UnicodeError):
        return None
    return {
        "path": path,
        "content": content,
        "content_hex": bytes_to_hex(payload),
        "append": append,
        "encoding": encoding,
    }


def _build_rename(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    src = normalize_path(bound.arguments["src"])
    dst = normalize_path(bound.arguments["dst"])
    if src is None or dst is None:
        return None
    return {"src": src, "dst": dst}


def _build_replace_in_file(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    file_path = normalize_path(bound.arguments["file_path"])
    search = bound.arguments["search"]
    replace = bound.arguments["replace"]
    strict = bound.arguments["strict"]
    encoding = _encoding(bound.arguments["encoding"])
    regex = bound.arguments["regex"]
    flags = bound.arguments["flags"]
    if (
        file_path is None
        or not isinstance(search, str)
        or not isinstance(replace, str)
        or type(strict) is not bool
        or encoding is None
        or type(regex) is not bool
    ):
        return None
    try:
        flags_value = int(flags)
    except (TypeError, ValueError):
        return None
    return {
        "file_path": file_path,
        "search": search,
        "replace": replace,
        "strict": strict,
        "encoding": encoding,
        "regex": regex,
        "flags": flags_value,
    }


def _build_patch(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    conanfile = bound.arguments["conanfile"]
    source_folder_raw = getattr(conanfile, "source_folder", None)
    source_folder = normalize_path(source_folder_raw)
    if source_folder is None:
        return None
    base_path = bound.arguments["base_path"]
    if base_path:
        base_path_normalized = normalize_path(base_path)
        if base_path_normalized is None:
            return None
        root = os.path.join(source_folder, base_path_normalized)
    else:
        root = source_folder
    patch_file_raw = bound.arguments["patch_file"]
    patch_string_raw = bound.arguments["patch_string"]
    patch_file: str | None = None
    patch_string: str | None = None
    if patch_file_raw:
        patch_file_value = normalize_path(patch_file_raw)
        export_sources = normalize_path(getattr(conanfile, "export_sources_folder", None))
        if patch_file_value is None or export_sources is None:
            return None
        patch_path = os.path.join(export_sources, patch_file_value)
        try:
            with open(patch_path, "rb") as stream:
                patch_bytes = stream.read()
        except OSError:
            return None
        patch_file = os.path.abspath(patch_path)
    else:
        if not isinstance(patch_string_raw, str):
            return None
        patch_string = patch_string_raw
        patch_bytes = patch_string_raw.encode()
    strip = bound.arguments["strip"]
    fuzz = bound.arguments["fuzz"]
    if type(strip) is not int or type(fuzz) is not bool:
        return None
    return {
        "root": os.path.abspath(root),
        "patch_file": patch_file,
        "patch_string": patch_string,
        "patch_content_hex": bytes_to_hex(patch_bytes),
        "strip": strip,
        "fuzz": fuzz,
    }


def _build_replace_prefix(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    pc_file_value = bound.arguments.get("pc_file")
    if pc_file_value is None:
        pc_file_value = bound.arguments.get("path")
    prefix = bound.arguments.get("prefix")
    pc_file = normalize_path(pc_file_value)
    if pc_file is None or not isinstance(prefix, str):
        return None
    return {"pc_file": pc_file, "prefix": prefix}


def _build_rm(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    pattern = bound.arguments["pattern"]
    folder = normalize_path(bound.arguments["folder"])
    recursive = bound.arguments["recursive"]
    excludes = normalize_excludes(bound.arguments["excludes"])
    if (
        not isinstance(pattern, str)
        or folder is None
        or type(recursive) is not bool
        or excludes is None
    ):
        return None
    return {
        "pattern": pattern,
        "folder": folder,
        "recursive": recursive,
        "excludes": excludes,
    }


def _build_single_path(name: str) -> Any:
    def build(bound: inspect.BoundArguments) -> dict[str, Any] | None:
        path = normalize_path(bound.arguments[name])
        return None if path is None else {"path": path}

    return build


def _build_unzip(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    filename = normalize_path(bound.arguments["filename"])
    destination = normalize_path(bound.arguments["destination"])
    keep_permissions = bound.arguments["keep_permissions"]
    pattern = bound.arguments["pattern"]
    strip_root = bound.arguments["strip_root"]
    extract_filter = bound.arguments["extract_filter"]
    excludes = normalize_excludes(bound.arguments["excludes"])
    if (
        filename is None
        or destination is None
        or type(keep_permissions) is not bool
        or (pattern is not None and not isinstance(pattern, str))
        or type(strip_root) is not bool
        or (extract_filter is not None and not isinstance(extract_filter, str))
        or excludes is None
    ):
        return None
    return {
        "filename": filename,
        "destination": destination,
        "keep_permissions": keep_permissions,
        "pattern": pattern,
        "strip_root": strip_root,
        "extract_filter": extract_filter,
        "excludes": excludes,
    }


def _build_untargz(bound: inspect.BoundArguments) -> dict[str, Any] | None:
    filename = normalize_path(bound.arguments["filename"])
    destination = normalize_path(bound.arguments["destination"])
    pattern = bound.arguments["pattern"]
    strip_root = bound.arguments["strip_root"]
    extract_filter = bound.arguments["extract_filter"]
    excludes = normalize_excludes(bound.arguments["excludes"])
    if (
        filename is None
        or destination is None
        or (pattern is not None and not isinstance(pattern, str))
        or type(strip_root) is not bool
        or (extract_filter is not None and not isinstance(extract_filter, str))
        or excludes is None
    ):
        return None
    return {
        "filename": filename,
        "destination": destination,
        "pattern": pattern,
        "strip_root": strip_root,
        "extract_filter": extract_filter,
        "excludes": excludes,
    }


def _fallback_replace_prefix_in_pc_file(conanfile: Any, pc_file: Any, prefix: str) -> None:
    del conanfile
    path = os.fspath(pc_file)
    with open(path, encoding="utf-8", newline="") as stream:
        content = stream.read()
    lines: list[str] = []
    for line in content.splitlines(keepends=True):
        if line.startswith("prefix="):
            ending = ""
            if line.endswith("\r\n"):
                ending = "\r\n"
            elif line.endswith(("\n", "\r")):
                ending = line[-1]
            line = f"prefix={prefix}{ending}"
        lines.append(line)
    with open(path, "w", encoding="utf-8", newline="") as stream:
        stream.write("".join(lines))


def _patch_symbol(
    modules: list[Any],
    attribute: str,
    api: str,
    builder: Any,
    wrappers: dict[int, Any],
) -> None:
    candidates = [
        (module, getattr(module, attribute))
        for module in modules
        if hasattr(module, attribute)
    ]
    if not candidates:
        return
    unpatched = [
        function
        for _, function in candidates
        if not getattr(function, "__conansnap_patch__", False)
    ]
    if unpatched:
        original = unpatched[0]
        key = id(original)
        wrapper = wrappers.get(key)
        if wrapper is None:
            wrapper = wrap_function(original, api, builder)
            wrappers[key] = wrapper
    else:
        wrapper = candidates[0][1]
    for module, _ in candidates:
        setattr(module, attribute, wrapper)


def install_conan_files_patches() -> None:
    package = importlib.import_module("conan.tools.files")
    files_module = importlib.import_module("conan.tools.files.files")
    copy_module = importlib.import_module("conan.tools.files.copy_pattern")
    patches_module = importlib.import_module("conan.tools.files.patches")
    if not hasattr(package, "replace_prefix_in_pc_file") and not hasattr(
        files_module, "replace_prefix_in_pc_file"
    ):
        vars(files_module)["replace_prefix_in_pc_file"] = _fallback_replace_prefix_in_pc_file
    wrappers: dict[int, Any] = {}
    _patch_symbol(
        [package, copy_module],
        "copy",
        "conan.copy",
        _build_copy,
        wrappers,
    )
    _patch_symbol([package, files_module], "save", "conan.save", _build_save, wrappers)
    _patch_symbol(
        [package, files_module],
        "rename",
        "conan.rename",
        _build_rename,
        wrappers,
    )
    _patch_symbol(
        [package, files_module],
        "replace_in_file",
        "conan.replace_in_file",
        _build_replace_in_file,
        wrappers,
    )
    _patch_symbol([package, patches_module], "patch", "conan.patch", _build_patch, wrappers)
    _patch_symbol(
        [package, files_module],
        "replace_prefix_in_pc_file",
        "conan.replace_prefix_in_pc_file",
        _build_replace_prefix,
        wrappers,
    )
    _patch_symbol([package, files_module], "rm", "conan.rm", _build_rm, wrappers)
    _patch_symbol(
        [package, files_module],
        "rmdir",
        "conan.rmdir",
        _build_single_path("path"),
        wrappers,
    )
    _patch_symbol(
        [package, files_module],
        "mkdir",
        "conan.mkdir",
        _build_single_path("path"),
        wrappers,
    )
    _patch_symbol([package, files_module], "unzip", "conan.unzip", _build_unzip, wrappers)
    _patch_symbol(
        [package, files_module],
        "untargz",
        "conan.untargz",
        _build_untargz,
        wrappers,
    )
    for name in ("untargz", "replace_prefix_in_pc_file"):
        if name not in vars(package) and name in vars(files_module):
            vars(package)[name] = vars(files_module)[name]
