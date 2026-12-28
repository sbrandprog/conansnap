from pathlib import Path
from typing import Any

from conansnap.errors import ExportError
from conansnap.model.file_ops import (
    FILE_API_SPECS,
    FileOperation,
    ParamSpec,
    bytes_to_hex,
    encode_text_bytes,
    hex_to_bytes,
    translate_newlines,
)
from conansnap.model.replay import ReplayFileOperation
from conansnap.relocation.roots import RootRegistry
from conansnap.relocation.text import relocate_plain_text


def _relocate_path(
    value: str,
    registry: RootRegistry,
    preferred_node_id: str | None,
) -> str:
    path = Path(value)
    if not path.is_absolute():
        return value
    return registry.relocate_path(path, preferred_node_id=preferred_node_id)


def _encode_content(
    content: str,
    encoding: str,
    errors: str = "strict",
    newline: str | None = None,
) -> str:
    try:
        return bytes_to_hex(encode_text_bytes(content, encoding, errors, newline))
    except (LookupError, UnicodeError) as exc:
        raise ExportError(
            f"Cannot encode relocated file operation content with {encoding}: {exc}"
        ) from exc


def relocate_file_operation(
    operation: FileOperation, registry: RootRegistry
) -> ReplayFileOperation:
    specs = FILE_API_SPECS.get(operation.api)
    if specs is None:
        raise ExportError(f"Unsupported file operation API: {operation.api}")
    parameters = dict(operation.parameters)
    node_id = operation.node.stable_id
    try:
        return _relocate_file_operation_parameters(
            operation, specs, parameters, registry, node_id
        )
    except ExportError as exc:
        raise ExportError(
            f"Failed to relocate file operation {operation.operation_id} "
            f"for node {operation.node.reference}: {exc}"
        ) from exc


def _relocate_file_operation_parameters(
    operation: FileOperation,
    specs: tuple[ParamSpec, ...],
    parameters: dict[str, Any],
    registry: RootRegistry,
    node_id: str,
) -> ReplayFileOperation:
    for spec in specs:
        value = parameters[spec.name]
        if spec.kind == "path":
            parameters[spec.name] = _relocate_path(value, registry, node_id)
        elif spec.kind == "opt_path" and value is not None:
            parameters[spec.name] = _relocate_path(value, registry, node_id)

    if operation.api == "conan.save":
        content = relocate_plain_text(parameters["content"], registry, node_id)
        parameters["content"] = content
        if "@@SNAPSHOT_" in content:
            parameters["content_hex"] = ""
        else:
            parameters["content_hex"] = _encode_content(content, parameters["encoding"])
    elif operation.api == "pathlib.write_text":
        content = relocate_plain_text(parameters["content"], registry, node_id)
        content = translate_newlines(content, parameters["newline"])
        parameters["content"] = content
        if "@@SNAPSHOT_" in content:
            parameters["content_hex"] = ""
        else:
            parameters["content_hex"] = _encode_content(
                content,
                parameters["encoding"],
                parameters["errors"],
                None,
            )
    elif operation.api == "conan.replace_in_file":
        parameters["search"] = relocate_plain_text(
            parameters["search"], registry, node_id
        )
        parameters["replace"] = relocate_plain_text(
            parameters["replace"], registry, node_id
        )
    elif operation.api == "conan.patch":
        if parameters["patch_string"] is not None:
            parameters["patch_string"] = relocate_plain_text(
                parameters["patch_string"], registry, node_id
            )
        raw_patch = hex_to_bytes(parameters["patch_content_hex"])
        try:
            patch_text = raw_patch.decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            relocated_patch = relocate_plain_text(patch_text, registry, node_id)
            parameters["patch_content_hex"] = bytes_to_hex(relocated_patch.encode("utf-8"))
    elif operation.api == "conan.replace_prefix_in_pc_file":
        parameters["prefix"] = relocate_plain_text(
            parameters["prefix"], registry, node_id
        )

    return ReplayFileOperation(
        original_operation_id=operation.operation_id,
        api=operation.api,
        cwd=registry.relocate_path(Path(operation.cwd), preferred_node_id=node_id),
        parameters=parameters,
    )
