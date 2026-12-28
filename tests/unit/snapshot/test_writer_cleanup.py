from dataclasses import replace
from pathlib import Path

from conansnap.config.models import CleanupConfig
from conansnap.snapshot.writer import write_snapshot


def test_writer_applies_cleanup_only_to_snapshot_source_copy(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path)
    source = plan.nodes["main"].frozen_source
    generated = plan.nodes["main"].generated_source
    assert generated is not None
    (source / "README.md").write_text("docs", encoding="utf-8")
    (source / "conanfile.py").write_text("recipe", encoding="utf-8")
    (source / "LICENSE").write_text("license", encoding="utf-8")
    (generated / "README.md").write_text("generated docs", encoding="utf-8")
    src_dir = source / "src"
    src_dir.mkdir()
    (src_dir / "main.c").write_text("int main;", encoding="utf-8")
    plan = replace(plan, cleanup=CleanupConfig())

    output = write_snapshot(plan, tmp_path / "snapshot")

    assert not (output / "sources/main/README.md").exists()
    assert not (output / "sources/main/conanfile.py").exists()
    assert (output / "sources/main/LICENSE").is_file()
    assert (output / "sources/main/src/main.c").is_file()
    assert (output / "generated/main/README.md").is_file()
    assert (source / "README.md").is_file()
    assert (source / "conanfile.py").is_file()


def test_writer_keeps_source_files_when_cleanup_disabled(
    replay_plan_factory, tmp_path: Path
) -> None:
    plan = replay_plan_factory(tmp_path)
    source = plan.nodes["main"].frozen_source
    (source / "README.md").write_text("docs", encoding="utf-8")
    plan = replace(plan, cleanup=CleanupConfig(enabled=False))

    output = write_snapshot(plan, tmp_path / "snapshot")

    assert (output / "sources/main/README.md").read_text(encoding="utf-8") == "docs"
