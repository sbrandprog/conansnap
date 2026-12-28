import json
from pathlib import Path

import pytest

from conansnap.capture.staging import CaptureStaging
from conansnap.errors import ExportError
from conansnap.model.graph import NodeContext


def node(source: Path, generated: Path, consumer: bool = False) -> NodeContext:
    return NodeContext(
        reference="main" if consumer else "pkg/1.0",
        package_id=None if consumer else "package-id",
        context="host",
        recipe_folder=str(source),
        source_folder=str(source),
        build_folder=None,
        generators_folder=str(generated),
        package_folder=None,
        consumer=consumer,
    )


def test_source_and_generated_are_staged_once(tmp_path: Path) -> None:
    source = tmp_path / "source"
    generated = tmp_path / "generated"
    source.mkdir()
    generated.mkdir()
    (source / "marker.txt").write_text("original", encoding="utf-8")
    (generated / "conan_toolchain.cmake").write_text("toolchain", encoding="utf-8")
    current = node(source, generated)
    staging = CaptureStaging(tmp_path / "staging")

    frozen = staging.capture_source(current)
    frozen_generated = staging.capture_generated(current)
    (source / "marker.txt").write_text("changed", encoding="utf-8")
    (generated / "conan_toolchain.cmake").write_text("changed", encoding="utf-8")

    assert staging.capture_source(current) == frozen
    assert staging.capture_generated(current) == frozen_generated
    assert (frozen / "marker.txt").read_text(encoding="utf-8") == "original"
    assert (frozen_generated / "conan_toolchain.cmake").read_text(encoding="utf-8") == "toolchain"


def test_phase_events_are_flushed(tmp_path: Path) -> None:
    source = tmp_path / "source"
    generated = tmp_path / "generated"
    current = node(source, generated)
    staging = CaptureStaging(tmp_path / "staging")

    staging.record_phase(current, "generate")
    staging.record_phase(current, "build")

    events = [
        json.loads(line) for line in staging.events_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [event["phase"] for event in events] == ["generate", "build"]
    assert [event["sequence"] for event in events] == [1, 2]
    assert events[0]["node"]["reference"] == "pkg/1.0"


@pytest.mark.parametrize("generated_link", [False, True])
def test_symlinks_are_rejected_before_staging(tmp_path: Path, generated_link: bool) -> None:
    source = tmp_path / "source"
    generated = tmp_path / "generated"
    source.mkdir()
    generated.mkdir()
    (source / "source.txt").write_text("source", encoding="utf-8")
    (generated / "toolchain.cmake").write_text("generated", encoding="utf-8")
    linked_root = generated if generated_link else source
    target = "toolchain.cmake" if generated_link else "source.txt"
    (linked_root / "link").symlink_to(linked_root / target)
    staging = CaptureStaging(tmp_path / "staging")

    with pytest.raises(ExportError, match="must not contain symbolic links"):
        if generated_link:
            staging.capture_generated(node(source, generated))
        else:
            staging.capture_source(node(source, generated))


def test_main_identity_collision_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source"
    generated = tmp_path / "generated"
    staging = CaptureStaging(tmp_path / "staging")
    first = node(source, generated, consumer=True)
    second = NodeContext(
        reference="other",
        package_id=first.package_id,
        context=first.context,
        recipe_folder=first.recipe_folder,
        source_folder=first.source_folder,
        build_folder=first.build_folder,
        generators_folder=first.generators_folder,
        package_folder=first.package_folder,
        consumer=True,
    )

    staging.record_phase(first, "build")
    with pytest.raises(ExportError, match="identity collision"):
        staging.record_phase(second, "build")
