from pathlib import Path
from typing import Any

import pytest

from conansnap.conan.commands import ConanCommandResult
from conansnap.conan.home import HOME_MARKER, conan_home_session
from conansnap.config.loader import load_config
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform


class FakeRunner:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[list[str], Path]] = []
        self.fail = fail

    def run(self, arguments: list[str], home: Path) -> ConanCommandResult:
        self.calls.append((arguments, home))
        if self.fail:
            raise ExportError("configuration failed")
        return ConanCommandResult(tuple(arguments), 0, "", "")


def make_context(data: dict[str, Any], make_config_file: Any, tmp_path: Path) -> tuple[Any, Any]:
    data["conan_home"]["path"] = "./home"
    loaded = load_config(make_config_file(data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    return loaded, layout


def test_home_is_initialized_once_and_then_reused(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    export_data["conan_home"]["config_install"] = [
        {"source": "./config-one", "type": "dir"},
        {"source": "./config-two", "type": "file", "args": "custom-args"},
    ]
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    runner = FakeRunner()

    with conan_home_session(loaded, layout, UnixPlatform(), runner=runner) as session:
        assert session.initialized_now is True
        assert session.marker == layout.conan_home / HOME_MARKER
        assert session.marker.is_file()

    assert len(runner.calls) == 2
    assert runner.calls[0][0] == [
        "config",
        "install",
        str(tmp_path / "config-one"),
        "--type",
        "dir",
    ]
    assert runner.calls[1][0] == [
        "config",
        "install",
        str(tmp_path / "config-two"),
        "--type",
        "file",
        "--args",
        "custom-args",
    ]
    assert all(home == layout.conan_home for _, home in runner.calls)

    with conan_home_session(loaded, layout, UnixPlatform(), runner=runner) as session:
        assert session.initialized_now is False

    assert len(runner.calls) == 2


def test_failed_initialization_does_not_create_marker(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)

    with pytest.raises(ExportError, match="configuration failed"):
        with conan_home_session(loaded, layout, UnixPlatform(), runner=FakeRunner(fail=True)):
            pass

    assert not (layout.conan_home / HOME_MARKER).exists()


def test_temporary_files_are_cleaned_but_marker_is_preserved(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)

    with conan_home_session(loaded, layout, UnixPlatform(), runner=FakeRunner()) as session:
        temporary = session.path / "extensions" / "hooks" / "conansnap_hook.py"
        temporary.parent.mkdir(parents=True)
        temporary.write_text("temporary", encoding="utf-8")
        session.register_temporary_path(temporary)

    assert not temporary.exists()
    assert session.marker.is_file()


def test_tracing_hook_is_unique_and_preserves_permanent_hooks(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)

    with conan_home_session(loaded, layout, UnixPlatform(), runner=FakeRunner()) as session:
        permanent = session.path / "extensions" / "hooks" / "hook_conansnap.py"
        permanent.parent.mkdir(parents=True, exist_ok=True)
        permanent.write_text("permanent", encoding="utf-8")
        temporary = session.install_tracing_hook()
        assert temporary.name == f"hook_conansnap_{layout.export_id}.py"
        assert temporary != permanent

    assert not temporary.exists()
    assert permanent.read_text(encoding="utf-8") == "permanent"


def test_temporary_path_outside_home_is_rejected(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)

    with conan_home_session(loaded, layout, UnixPlatform(), runner=FakeRunner()) as session:
        with pytest.raises(ExportError, match="outside home"):
            session.register_temporary_path(tmp_path / "outside")
        with pytest.raises(ExportError, match="outside home"):
            session.register_temporary_path(session.path / ".." / "outside")
        with pytest.raises(ExportError, match="protected CONAN_HOME"):
            session.register_temporary_path(session.marker)


def test_home_file_is_rejected(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    layout.conan_home.parent.mkdir(parents=True, exist_ok=True)
    layout.conan_home.write_text("not a directory", encoding="utf-8")

    with pytest.raises(ExportError, match="not a directory"):
        with conan_home_session(loaded, layout, UnixPlatform(), runner=FakeRunner()):
            pass
