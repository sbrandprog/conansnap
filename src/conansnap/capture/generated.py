import json
import locale
import os
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from conansnap.diagnostics.actions import log_event
from conansnap.errors import ExportError
from conansnap.matching import GlobMatcher
from conansnap.model.graph import NodeContext

RULES_FILENAME = "additional_generated_rules.json"
RECORDS_FILENAME = "additional_generated.jsonl"


@dataclass(frozen=True)
class GeneratedCaptureRule:
    index: int
    glob: str
    target_name: str | None
    required: bool
    matcher: GlobMatcher


def write_generated_capture_rules(
    staging_root: Path,
    rules: list[Any],
) -> None:
    records = [
        {
            "index": index,
            "glob": rule.glob,
            "target_name": rule.target_name,
            "required": bool(rule.required),
        }
        for index, rule in enumerate(rules)
    ]
    path = staging_root / RULES_FILENAME
    try:
        path.write_text(
            json.dumps(records, ensure_ascii=True, indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        raise ExportError(f"Failed to write generated capture rules {path}: {exc}") from exc


def load_generated_capture_rules(staging_root: Path) -> tuple[GeneratedCaptureRule, ...]:
    path = staging_root / RULES_FILENAME
    if not path.is_file():
        return ()
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ExportError(f"Failed to read generated capture rules {path}: {exc}") from exc
    rules: list[GeneratedCaptureRule] = []
    for record in records:
        target_name = record.get("target_name")
        try:
            matcher = GlobMatcher(str(record["glob"]))
        except ValueError as exc:
            raise ExportError(f"Invalid generated capture rule in {path}: {exc}") from exc
        rules.append(
            GeneratedCaptureRule(
                index=int(record["index"]),
                glob=str(record["glob"]),
                target_name=str(target_name) if target_name is not None else None,
                required=bool(record.get("required", True)),
                matcher=matcher,
            )
        )
    return tuple(rules)


def _build_roots(node: NodeContext) -> tuple[tuple[str, Path], ...]:
    candidates: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for role, value in (("build", node.build_folder), ("generators", node.generators_folder)):
        if value is None:
            continue
        path = Path(os.path.abspath(value))
        if path in seen:
            continue
        seen.add(path)
        if path.is_symlink():
            raise ExportError(
                f"Additional generated capture root is a symbolic link: {path}"
            )
        if not path.is_dir():
            continue
        candidates.append((role, path))
    return tuple(candidates)


def _read_text_file(path: Path) -> bytes:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ExportError(f"Failed to read additional generated file {path}: {exc}") from exc
    encoding = locale.getpreferredencoding(False)
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise ExportError(
            f"Additional generated file is not valid text in {encoding}: {path}"
        ) from exc
    if "\0" in text:
        raise ExportError(f"Additional generated file is binary: {path}")
    return data


def _append_record(staging_root: Path, record: dict[str, Any]) -> None:
    path = staging_root / RECORDS_FILENAME
    serialized = json.dumps(record, ensure_ascii=True, sort_keys=True)
    try:
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"{serialized}\n")
            stream.flush()
    except OSError as exc:
        raise ExportError(f"Failed to record additional generated template: {exc}") from exc


def capture_additional_generated(
    staging_root: Path,
    node: NodeContext,
    rules: tuple[GeneratedCaptureRule, ...],
) -> None:
    if not rules:
        return
    roots = _build_roots(node)
    if not roots:
        log_event(
            "GENERATED",
            f"No registered build roots available for {node.reference}",
            node=node.stable_id,
        )
        return
    staging_dir = staging_root / "additional_generated"
    try:
        staging_dir.mkdir(exist_ok=True)
    except OSError as exc:
        raise ExportError(
            f"Failed to create additional generated staging directory: {exc}"
        ) from exc

    for rule in rules:
        rule_matches = 0
        for role, root in roots:
            log_event(
                "GENERATED",
                f"Searching rule {rule.index} glob={rule.glob!r} "
                f"target_name={rule.target_name!r} required={rule.required} "
                f"for {node.reference} in {role} root {root}",
                node=node.stable_id,
            )
            nested = tuple(
                other
                for _, other in roots
                if other != root and root in other.parents
            )
            rule_matches += _walk_root(
                staging_root,
                staging_dir,
                node,
                rule,
                role,
                root,
                root,
                PurePosixPath(),
                nested,
            )
        if rule_matches == 0:
            log_event(
                "GENERATED",
                f"No matches for generated capture rule {rule.index} "
                f"glob={rule.glob!r} for {node.reference}",
                node=node.stable_id,
            )


def _walk_root(
    staging_root: Path,
    staging_dir: Path,
    node: NodeContext,
    rule: GeneratedCaptureRule,
    source_role: str,
    source_root: Path,
    current: Path,
    relative: PurePosixPath,
    nested_roots: tuple[Path, ...],
) -> int:
    matches = 0
    try:
        entries = sorted(os.scandir(current), key=lambda entry: entry.name)
    except OSError as exc:
        raise ExportError(
            f"Failed to inspect build tree for additional generated capture "
            f"for node {node.reference} in {current}: {exc}"
        ) from exc
    for entry in entries:
        child_relative = (
            relative / entry.name if relative.parts else PurePosixPath(entry.name)
        )
        matched = rule.matcher.matches(child_relative.as_posix())
        entry_path = Path(entry.path)
        if matched:
            if entry.is_symlink():
                log_event(
                    "GENERATED",
                    f"Additional generated capture matched symbolic link {entry_path}",
                    node=node.stable_id,
                )
                raise ExportError(
                    f"Additional generated capture matched a symbolic link: {entry_path}"
                )
            if not entry.is_file(follow_symlinks=False):
                log_event(
                    "GENERATED",
                    f"Additional generated capture matched non-regular file {entry_path}",
                    node=node.stable_id,
                )
                raise ExportError(
                    f"Additional generated capture matched a non-regular file: {entry_path}"
                )
            data = _read_text_file(entry_path)
            try:
                mode = stat.S_IMODE(entry_path.stat().st_mode)
            except OSError as exc:
                raise ExportError(
                    f"Failed to inspect additional generated file {entry_path}: {exc}"
                ) from exc
            staging_name = f"{uuid.uuid4().hex}.bin"
            staging_file = staging_dir / staging_name
            try:
                staging_file.write_bytes(data)
                staging_file.chmod(mode)
            except OSError as exc:
                raise ExportError(
                    f"Failed to stage additional generated file {entry_path}: {exc}"
                ) from exc
            parent = child_relative.parent
            name = rule.target_name or child_relative.name
            destination = (
                parent / name if parent != PurePosixPath(".") else PurePosixPath(name)
            )
            _append_record(
                staging_root,
                {
                    "node_id": node.stable_id,
                    "rule_index": rule.index,
                    "destination": destination.as_posix(),
                    "staging_file": staging_file.relative_to(staging_root).as_posix(),
                    "source_root": source_root.as_posix(),
                    "source_role": source_role,
                },
            )
            log_event(
                "GENERATED",
                f"Captured {child_relative.as_posix()} from {source_role} root "
                f"{source_root} for rule {rule.index} ({rule.glob!r}) -> "
                f"{destination.as_posix()} (staging {staging_file.name})",
                node=node.stable_id,
            )
            matches += 1
            continue
        if entry.is_symlink():
            continue
        if entry_path in nested_roots:
            continue
        if entry.is_dir(follow_symlinks=False):
            matches += _walk_root(
                staging_root,
                staging_dir,
                node,
                rule,
                source_role,
                source_root,
                entry_path,
                child_relative,
                nested_roots,
            )
    return matches
