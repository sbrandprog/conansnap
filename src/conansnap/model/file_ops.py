import os
from dataclasses import asdict, dataclass
from typing import Any

from conansnap.model.graph import NodeContext


@dataclass(frozen=True)
class ParamSpec:
    name: str
    kind: str
    nullable: bool = False


FILE_API_SPECS: dict[str, tuple[ParamSpec, ...]] = {
    "conan.copy": (
        ParamSpec("pattern", "str_list"),
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
        ParamSpec("keep_path", "bool"),
        ParamSpec("excludes", "str_list"),
        ParamSpec("ignore_case", "bool"),
        ParamSpec("overwrite_equal", "bool"),
    ),
    "conan.save": (
        ParamSpec("path", "path"),
        ParamSpec("content", "str"),
        ParamSpec("content_hex", "hex"),
        ParamSpec("append", "bool"),
        ParamSpec("encoding", "str"),
    ),
    "conan.rename": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
    ),
    "conan.replace_in_file": (
        ParamSpec("file_path", "path"),
        ParamSpec("search", "str"),
        ParamSpec("replace", "str"),
        ParamSpec("strict", "bool"),
        ParamSpec("encoding", "str"),
        ParamSpec("regex", "bool"),
        ParamSpec("flags", "int"),
    ),
    "conan.patch": (
        ParamSpec("root", "path"),
        ParamSpec("patch_file", "opt_path"),
        ParamSpec("patch_string", "opt_str"),
        ParamSpec("patch_content_hex", "hex"),
        ParamSpec("strip", "int"),
        ParamSpec("fuzz", "bool"),
    ),
    "conan.replace_prefix_in_pc_file": (
        ParamSpec("pc_file", "path"),
        ParamSpec("prefix", "str"),
    ),
    "conan.rm": (
        ParamSpec("pattern", "str"),
        ParamSpec("folder", "path"),
        ParamSpec("recursive", "bool"),
        ParamSpec("excludes", "str_list"),
    ),
    "conan.rmdir": (ParamSpec("path", "path"),),
    "conan.mkdir": (ParamSpec("path", "path"),),
    "conan.unzip": (
        ParamSpec("filename", "path"),
        ParamSpec("destination", "path"),
        ParamSpec("keep_permissions", "bool"),
        ParamSpec("pattern", "opt_str"),
        ParamSpec("strip_root", "bool"),
        ParamSpec("extract_filter", "opt_str"),
        ParamSpec("excludes", "str_list"),
    ),
    "conan.untargz": (
        ParamSpec("filename", "path"),
        ParamSpec("destination", "path"),
        ParamSpec("pattern", "opt_str"),
        ParamSpec("strip_root", "bool"),
        ParamSpec("extract_filter", "opt_str"),
        ParamSpec("excludes", "str_list"),
    ),
    "pathlib.write_text": (
        ParamSpec("path", "path"),
        ParamSpec("content", "str"),
        ParamSpec("content_hex", "hex"),
        ParamSpec("encoding", "str"),
        ParamSpec("errors", "str"),
        ParamSpec("newline", "opt_str"),
    ),
    "pathlib.write_bytes": (
        ParamSpec("path", "path"),
        ParamSpec("content_hex", "hex"),
    ),
    "pathlib.touch": (
        ParamSpec("path", "path"),
        ParamSpec("mode", "int"),
        ParamSpec("exist_ok", "bool"),
    ),
    "pathlib.mkdir": (
        ParamSpec("path", "path"),
        ParamSpec("mode", "int"),
        ParamSpec("parents", "bool"),
        ParamSpec("exist_ok", "bool"),
    ),
    "pathlib.rename": (
        ParamSpec("path", "path"),
        ParamSpec("target", "path"),
    ),
    "pathlib.replace": (
        ParamSpec("path", "path"),
        ParamSpec("target", "path"),
    ),
    "pathlib.unlink": (
        ParamSpec("path", "path"),
        ParamSpec("missing_ok", "bool"),
    ),
    "pathlib.rmdir": (ParamSpec("path", "path"),),
    "os.remove": (ParamSpec("path", "path"),),
    "os.unlink": (ParamSpec("path", "path"),),
    "os.rename": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
    ),
    "os.replace": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
    ),
    "os.mkdir": (
        ParamSpec("path", "path"),
        ParamSpec("mode", "int"),
    ),
    "os.makedirs": (
        ParamSpec("path", "path"),
        ParamSpec("mode", "int"),
        ParamSpec("exist_ok", "bool"),
    ),
    "os.rmdir": (ParamSpec("path", "path"),),
    "os.removedirs": (ParamSpec("path", "path"),),
    "os.chmod": (
        ParamSpec("path", "path"),
        ParamSpec("mode", "int"),
        ParamSpec("follow_symlinks", "bool"),
    ),
    "os.chown": (
        ParamSpec("path", "path"),
        ParamSpec("uid", "int"),
        ParamSpec("gid", "int"),
        ParamSpec("follow_symlinks", "bool"),
    ),
    "os.truncate": (
        ParamSpec("path", "path"),
        ParamSpec("length", "int"),
    ),
    "os.utime": (
        ParamSpec("path", "path"),
        ParamSpec("atime_ns", "opt_int"),
        ParamSpec("mtime_ns", "opt_int"),
        ParamSpec("follow_symlinks", "bool"),
    ),
    "shutil.copy": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
        ParamSpec("follow_symlinks", "bool"),
    ),
    "shutil.copy2": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
        ParamSpec("follow_symlinks", "bool"),
    ),
    "shutil.copyfile": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
        ParamSpec("follow_symlinks", "bool"),
    ),
    "shutil.copytree": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
        ParamSpec("symlinks", "bool"),
        ParamSpec("ignore_dangling_symlinks", "bool"),
        ParamSpec("dirs_exist_ok", "bool"),
        ParamSpec("copy_function", "str"),
    ),
    "shutil.copymode": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
        ParamSpec("follow_symlinks", "bool"),
    ),
    "shutil.copystat": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
        ParamSpec("follow_symlinks", "bool"),
    ),
    "shutil.move": (
        ParamSpec("src", "path"),
        ParamSpec("dst", "path"),
        ParamSpec("copy_function", "str"),
    ),
    "shutil.rmtree": (
        ParamSpec("path", "path"),
        ParamSpec("ignore_errors", "bool"),
    ),
    "shutil.chown": (
        ParamSpec("path", "path"),
        ParamSpec("user", "user"),
        ParamSpec("group", "user"),
    ),
}


def bytes_to_hex(data: bytes) -> str:
    return data.hex()


def hex_to_bytes(value: str) -> bytes:
    return bytes.fromhex(value)


def translate_newlines(text: str, newline: str | None) -> str:
    if newline is None:
        return text.replace("\n", os.linesep)
    if newline in {"", "\n"}:
        return text
    if newline == "\r":
        return text.replace("\n", "\r")
    if newline == "\r\n":
        return text.replace("\n", "\r\n")
    return text


def encode_text_bytes(
    text: str,
    encoding: str,
    errors: str = "strict",
    newline: str | None = None,
) -> bytes:
    translated = translate_newlines(text, newline)
    return translated.encode(encoding, errors)


def _is_int(value: Any) -> bool:
    return type(value) is int


def _is_number(value: Any) -> bool:
    return type(value) in {int, float}


def _validate_value(spec: ParamSpec, value: Any) -> Any:
    kind = spec.kind
    if value is None:
        if spec.nullable or kind in {"opt_str", "opt_path", "opt_int", "user"}:
            return None
        raise ValueError(f"Parameter {spec.name} must not be null")
    if kind in {"path", "str", "hex"}:
        if not isinstance(value, str):
            raise ValueError(f"Parameter {spec.name} must be a string")
        if kind == "hex":
            try:
                bytes.fromhex(value)
            except ValueError as exc:
                raise ValueError(f"Parameter {spec.name} must be hexadecimal") from exc
        return value
    if kind in {"opt_path", "opt_str"}:
        if not isinstance(value, str):
            raise ValueError(f"Parameter {spec.name} must be a string or null")
        return value
    if kind in {"opt_int"}:
        if not _is_int(value):
            raise ValueError(f"Parameter {spec.name} must be an integer or null")
        return value
    if kind == "int":
        if not _is_int(value):
            raise ValueError(f"Parameter {spec.name} must be an integer")
        return value
    if kind == "bool":
        if type(value) is not bool:
            raise ValueError(f"Parameter {spec.name} must be a boolean")
        return value
    if kind == "str_list":
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError(f"Parameter {spec.name} must be a list of strings")
        return list(value)
    if kind == "user":
        if not (isinstance(value, str) or _is_int(value)):
            raise ValueError(f"Parameter {spec.name} must be a string, integer, or null")
        return value
    raise ValueError(f"Unknown parameter kind {kind}")


def validate_file_parameters(api: str, parameters: dict[str, Any]) -> dict[str, Any]:
    specs = FILE_API_SPECS.get(api)
    if specs is None:
        raise ValueError(f"Unsupported file operation API: {api}")
    expected = {spec.name for spec in specs}
    if set(parameters) != expected:
        missing = sorted(expected - set(parameters))
        extra = sorted(set(parameters) - expected)
        raise ValueError(
            f"Invalid parameters for {api}: missing={missing}, unexpected={extra}"
        )
    return {spec.name: _validate_value(spec, parameters[spec.name]) for spec in specs}


@dataclass(frozen=True)
class FileOperation:
    operation_id: str
    sequence: int
    node: NodeContext
    phase: str
    cwd: str
    api: str
    parameters: dict[str, Any]

    def to_record(self) -> dict[str, Any]:
        record = asdict(self)
        record["kind"] = "file"
        return record

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> "FileOperation":
        if record.get("kind") != "file":
            raise ValueError(f"Unsupported trace operation kind: {record.get('kind')}")
        api = record["api"]
        if not isinstance(api, str):
            raise ValueError("File operation API must be a string")
        parameters = record["parameters"]
        if not isinstance(parameters, dict):
            raise ValueError("File operation parameters must be an object")
        validated = validate_file_parameters(api, parameters)
        sequence = record["sequence"]
        if not _is_int(sequence):
            raise ValueError("File operation sequence must be an integer")
        phase = record["phase"]
        if not isinstance(phase, str):
            raise ValueError("File operation phase must be a string")
        cwd = record["cwd"]
        if not isinstance(cwd, str):
            raise ValueError("File operation cwd must be a string")
        operation_id = record["operation_id"]
        if not isinstance(operation_id, str):
            raise ValueError("File operation id must be a string")
        return cls(
            operation_id=operation_id,
            sequence=sequence,
            node=NodeContext(**record["node"]),
            phase=phase,
            cwd=cwd,
            api=api,
            parameters=validated,
        )
