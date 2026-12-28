import hashlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform
from conansnap.snapshot.writer import write_snapshot
from conansnap.verify.acceptance import verify_snapshot

pytestmark = pytest.mark.integration


def tree_hashes(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return result


def make_layout(
    tmp_path: Path,
    config_data: dict[str, Any],
    make_config_file: Any,
) -> ExportLayout:
    temp_root = tmp_path / "temporary"
    temp_root.mkdir()
    loaded = load_config(make_config_file(config_data))
    return ExportLayout.create(loaded, temp_root=temp_root, platform=UnixPlatform())


def test_verify_runs_written_snapshot_twice_and_preserves_output(
    replay_plan_factory,
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    plan = replay_plan_factory(tmp_path)
    snapshot = write_snapshot(plan, tmp_path / "snapshot")
    original_hashes = tree_hashes(snapshot)
    layout = make_layout(tmp_path, config_data, make_config_file)

    verify_snapshot(layout, UnixPlatform(), snapshot)

    assert not layout.verify_root.exists()
    assert tree_hashes(snapshot) == original_hashes
    assert not (snapshot / "work").exists()
    assert not (snapshot / "out").exists()


def test_verify_failure_cleans_working_copy_and_does_not_modify_output(
    replay_plan_factory,
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    plan = replay_plan_factory(tmp_path)
    operation = plan.phases[0].operations[0]
    failing = replace(operation, command="exit 3", return_code=0)
    plan = replace(plan, phases=(replace(plan.phases[0], operations=(failing,)),))
    snapshot = write_snapshot(plan, tmp_path / "snapshot")
    original_hashes = tree_hashes(snapshot)
    layout = make_layout(tmp_path, config_data, make_config_file)

    with pytest.raises(ExportError, match="Verification build 1 failed with code 1") as error:
        verify_snapshot(layout, UnixPlatform(), snapshot)

    assert "returned 3; expected 0" in str(error.value)
    assert not layout.verify_root.exists()
    assert tree_hashes(snapshot) == original_hashes
