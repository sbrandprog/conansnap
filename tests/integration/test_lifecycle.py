from pathlib import Path
from typing import Any

import pytest

import conansnap.workflow as workflow_module
from conansnap.conan.commands import ConanCommandResult
from conansnap.conan.home import conan_home_session
from conansnap.config.loader import load_config
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.output import output_session
from conansnap.platforms.base import PlatformLock
from conansnap.platforms.unix import UnixPlatform

pytestmark = pytest.mark.integration


class FakeRunner:
    def run(self, arguments: list[str], home: Path) -> ConanCommandResult:
        return ConanCommandResult(tuple(arguments), 0, "", "")


class RecordingLock(PlatformLock):
    def __init__(self, delegate: PlatformLock, name: str, events: list[str]) -> None:
        self.delegate = delegate
        self.name = name
        self.events = events

    def acquire(self) -> None:
        self.delegate.acquire()
        self.events.append(f"acquire:{self.name}")

    def release(self) -> None:
        self.delegate.release()
        self.events.append(f"release:{self.name}")


class RecordingPlatform(UnixPlatform):
    def __init__(self) -> None:
        self.events: list[str] = []

    def lock_for(self, path: Path) -> PlatformLock:
        return RecordingLock(super().lock_for(path), path.name, self.events)


def test_output_and_home_locks_have_nested_order(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    export_data["conan_home"]["path"] = "./home"
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    platform = RecordingPlatform()

    with output_session(loaded, layout, platform, user_home=tmp_path / "user-home"):
        with conan_home_session(loaded, layout, platform, runner=FakeRunner()):
            assert platform.events == ["acquire:snapshot", "acquire:home"]

    assert platform.events == [
        "acquire:snapshot",
        "acquire:home",
        "release:home",
        "release:snapshot",
    ]


def test_home_lock_is_held_during_planning_and_verification(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    export_data["conan_home"]["path"] = "./home"
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    platform = UnixPlatform()
    capture = object()
    plan = object()

    monkeypatch.setattr(
        workflow_module,
        "capture_project",
        lambda *args: capture,
    )

    def check_plan(*args: Any) -> object:
        with pytest.raises(ExportError, match="Failed to acquire lock"):
            platform.lock_for(layout.conan_home).acquire()
        return plan

    monkeypatch.setattr(workflow_module, "build_replay_plan", check_plan)
    monkeypatch.setattr(workflow_module, "write_snapshot", lambda *args: layout.output)
    monkeypatch.setattr(workflow_module, "verify_snapshot", check_plan)
    monkeypatch.setattr(
        "conansnap.conan.home.ConanCommandRunner",
        lambda: FakeRunner(),
    )

    assert workflow_module.run_export(loaded, layout, platform) == layout.output
    lock = platform.lock_for(layout.conan_home)
    lock.acquire()
    lock.release()
