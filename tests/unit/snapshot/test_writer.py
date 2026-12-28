import stat
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from conansnap.errors import ExportError
from conansnap.model.replay import ReplayNode
from conansnap.snapshot.writer import write_snapshot


def test_writer_creates_only_source_only_snapshot(replay_plan_factory, tmp_path: Path) -> None:
    plan = replay_plan_factory(tmp_path)
    source = plan.nodes["main"].frozen_source
    (source / "project.yaml").write_text("name: demo\n", encoding="utf-8")
    executable = source / "tool.sh"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o755)
    generated = plan.nodes["main"].generated_source
    assert generated is not None
    (generated / "resource.bin").write_bytes(b"\x00\x01\xff")

    output = write_snapshot(plan, tmp_path / "snapshot")

    assert {path.name for path in output.iterdir()} == {"build.sh", "sources", "generated"}
    assert (output / "sources/main/source.txt").read_text(encoding="utf-8") == "frozen\n"
    assert (output / "sources/main/project.yaml").is_file()
    assert (output / "generated/main/resource.bin").read_bytes() == b"\x00\x01\xff"
    assert output.joinpath("sources/main/tool.sh").stat().st_mode & stat.S_IXUSR
    assert output.joinpath("build.sh").stat().st_mode & stat.S_IXUSR
    assert not (output / "work").exists()
    assert not (output / "out").exists()
    subprocess.run(["/bin/bash", "-n", str(output / "build.sh")], check=True)


def test_writer_preserves_distinct_node_identities(replay_plan_factory, tmp_path: Path) -> None:
    plan = replay_plan_factory(tmp_path)
    main = plan.nodes["main"]
    nodes = dict(plan.nodes)
    for revision in ("revision-one", "revision-two"):
        context = replace(
            main.node,
            reference=f"library/1.0#{revision}",
            package_id="same-package",
            consumer=False,
        )
        frozen = tmp_path / "capture" / "sources" / context.stable_id
        frozen.mkdir(parents=True)
        (frozen / "identity.txt").write_text(revision, encoding="utf-8")
        nodes[context.stable_id] = ReplayNode(
            node=context,
            frozen_source=frozen,
            generated_source=None,
            generated_text_files=(),
            root_ids={},
        )

    output = write_snapshot(replace(plan, nodes=nodes), tmp_path / "snapshot")

    identifiers = {path.name for path in (output / "sources").iterdir()}
    assert len(identifiers) == 3
    assert "main" in identifiers
    for node_id in nodes:
        if node_id != "main":
            assert (output / "sources" / node_id / "identity.txt").is_file()


def test_writer_rejects_symlinks_before_copying(replay_plan_factory, tmp_path: Path) -> None:
    plan = replay_plan_factory(tmp_path)
    source = plan.nodes["main"].frozen_source
    (source / "linked.txt").symlink_to(source / "source.txt")

    with pytest.raises(ExportError, match="must not contain symbolic links"):
        write_snapshot(plan, tmp_path / "snapshot")

    assert not (tmp_path / "snapshot" / "sources").exists()
