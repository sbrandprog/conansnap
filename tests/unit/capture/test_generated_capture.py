import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from conansnap.capture.generated import (
    capture_additional_generated,
    load_generated_capture_rules,
    write_generated_capture_rules,
)
from conansnap.errors import ExportError
from conansnap.model.graph import NodeContext


def make_node(build_folder: Path, generators_folder: Path | None = None) -> NodeContext:
    return NodeContext(
        reference="main/1.0",
        package_id="pid",
        context="host",
        recipe_folder=None,
        source_folder=None,
        build_folder=str(build_folder),
        generators_folder=str(generators_folder or build_folder),
        package_folder=None,
        consumer=True,
    )


def write_rules(staging: Path, rules: list[dict[str, object]]) -> None:
    objects = [
        SimpleNamespace(
            glob=rule["glob"],
            target_name=rule.get("target_name"),
            required=rule.get("required", True),
        )
        for rule in rules
    ]
    write_generated_capture_rules(staging, objects)


def read_records(staging: Path) -> list[dict[str, object]]:
    path = staging / "additional_generated.jsonl"
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line
    ]


def test_capture_additional_generated_respects_target_and_parent(
    tmp_path: Path,
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    build = tmp_path / "build"
    build.mkdir()
    (build / "nested").mkdir()
    (build / "nested" / ".configure-state.capture").write_text(
        "state", encoding="utf-8"
    )
    (build / "root.capture").write_text("root", encoding="utf-8")
    write_rules(
        staging,
        [
            {"glob": "**/.configure-state.capture", "target_name": ".configure-state"},
            {"glob": "root.capture", "required": False},
        ],
    )
    rules = load_generated_capture_rules(staging)

    capture_additional_generated(staging, make_node(build), rules)

    records = read_records(staging)
    destinations = {record["destination"] for record in records}
    assert destinations == {"nested/.configure-state", "root.capture"}
    for record in records:
        staged = staging / str(record["staging_file"])
        assert staged.is_file()
    by_dest = {record["destination"]: record for record in records}
    assert (staging / str(by_dest["nested/.configure-state"]["staging_file"])).read_text(
        encoding="utf-8"
    ) == "state"


def test_capture_additional_generated_rejects_binary_and_symlink(
    tmp_path: Path,
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    build = tmp_path / "build"
    build.mkdir()
    write_rules(staging, [{"glob": "**/*.capture"}])
    rules = load_generated_capture_rules(staging)

    (build / "bad.capture").write_bytes(b"\x00\x01")
    with pytest.raises(ExportError, match="binary"):
        capture_additional_generated(staging, make_node(build), rules)
    (build / "bad.capture").unlink()

    (build / "real.capture").write_text("x", encoding="utf-8")
    (build / "link.capture").symlink_to(build / "real.capture")
    with pytest.raises(ExportError, match="symbolic link"):
        capture_additional_generated(staging, make_node(build), rules)


def test_capture_additional_generated_searches_separate_roots(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    build = tmp_path / "build"
    generators = tmp_path / "generators"
    build.mkdir()
    generators.mkdir()
    (build / "a.capture").write_text("a", encoding="utf-8")
    (generators / "b.capture").write_text("b", encoding="utf-8")
    write_rules(staging, [{"glob": "**/*.capture"}])
    rules = load_generated_capture_rules(staging)

    capture_additional_generated(staging, make_node(build, generators), rules)

    records = read_records(staging)
    assert {record["destination"] for record in records} == {
        "a.capture",
        "b.capture",
    }
    roles = {record["destination"]: record["source_role"] for record in records}
    assert roles == {"a.capture": "build", "b.capture": "generators"}


def test_capture_additional_generated_searches_nested_roots_independently(
    tmp_path: Path,
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    build = tmp_path / "build"
    generators = build / "generators"
    generators.mkdir(parents=True)
    (build / "top.capture").write_text("top", encoding="utf-8")
    (generators / "nested.capture").write_text("nested", encoding="utf-8")
    write_rules(staging, [{"glob": "**/*.capture"}])
    rules = load_generated_capture_rules(staging)

    capture_additional_generated(staging, make_node(build, generators), rules)

    records = read_records(staging)
    assert {
        (record["source_role"], record["destination"]) for record in records
    } == {
        ("build", "top.capture"),
        ("generators", "nested.capture"),
    }


def test_capture_additional_generated_preserves_executable_mode(
    tmp_path: Path,
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    build = tmp_path / "build"
    build.mkdir()
    script = build / "tool.capture"
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    script.chmod(0o755)
    write_rules(staging, [{"glob": "**/*.capture"}])
    rules = load_generated_capture_rules(staging)

    capture_additional_generated(staging, make_node(build), rules)

    record = read_records(staging)[0]
    staged = staging / str(record["staging_file"])
    assert staged.stat().st_mode & 0o111 == 0o111
