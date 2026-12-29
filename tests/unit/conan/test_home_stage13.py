from pathlib import Path
from typing import Any

import pytest

from conansnap.conan.commands import ConanCommandResult
from conansnap.conan.home import ConanHomeSession, conan_home_session
from conansnap.config.loader import load_config
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.model.capture import RawCapture
from conansnap.platforms.unix import UnixPlatform


class FakeRunner:
    def __init__(self, fail_cleanup: bool = False) -> None:
        self.calls: list[tuple[list[str], Path]] = []
        self.fail_cleanup = fail_cleanup
        self.cleaned = False

    def run(self, arguments: list[str], home: Path) -> ConanCommandResult:
        self.calls.append((arguments, home))
        if arguments[:2] == ["cache", "clean"]:
            if self.fail_cleanup:
                raise ExportError("injected cache cleanup failure")
            self.cleaned = True
        return ConanCommandResult(tuple(arguments), 0, "", "")


def make_context(data: dict[str, Any], make_config_file: Any, tmp_path: Path) -> tuple[Any, Any]:
    data["conan_home"]["path"] = "./home"
    loaded = load_config(make_config_file(data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    return loaded, layout


def make_session(tmp_path: Path, runner: FakeRunner | None = None) -> ConanHomeSession:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    session = ConanHomeSession(path=home, runner=runner or FakeRunner())
    session.marker.write_text("", encoding="utf-8")
    return session


def make_raw_capture(staging_root: Path) -> RawCapture:
    return RawCapture(
        staging_root=staging_root,
        operations=(),
        phase_events=(),
        sources={},
        generated={},
        graph_path=staging_root / "metadata" / "graph.json",
        lockfile_path=staging_root / "metadata" / "conan.lock",
    )


def test_raw_capture_registration_cleans_build_results_and_preserves_permanent_content(
    tmp_path: Path,
) -> None:
    runner = FakeRunner()
    session = make_session(tmp_path, runner)
    profile = session.path / "profiles" / "default"
    profile.parent.mkdir()
    profile.write_text("permanent profile", encoding="utf-8")
    package = session.path / "p" / "recipe" / "p" / "package.txt"
    package.parent.mkdir(parents=True)
    package.write_text("permanent package", encoding="utf-8")

    session.register_build_results(make_raw_capture(tmp_path / "partial staging"))
    session.cleanup()

    assert runner.calls == [
        (["cache", "clean", "--build", "--temp"], session.path)
    ]
    assert runner.cleaned is True
    assert session.build_results_pending is False
    assert session.marker.is_file()
    assert profile.read_text(encoding="utf-8") == "permanent profile"
    assert package.read_text(encoding="utf-8") == "permanent package"


def test_cleanup_does_not_delete_source_cache(tmp_path: Path) -> None:
    class SourceDeletingRunner(FakeRunner):
        def run(self, arguments: list[str], home: Path) -> ConanCommandResult:
            if arguments[:2] == ["cache", "clean"] and "--source" in arguments:
                (home / "source-cache.txt").unlink(missing_ok=True)
            return super().run(arguments, home)

    runner = SourceDeletingRunner()
    session = make_session(tmp_path, runner)
    source_cache = session.path / "source-cache.txt"
    source_cache.write_text("cached source", encoding="utf-8")

    session.register_build_results(tmp_path / "partial staging")
    session.cleanup()

    assert runner.calls == [
        (["cache", "clean", "--build", "--temp"], session.path)
    ]
    assert source_cache.read_text(encoding="utf-8") == "cached source"


def test_cleanup_is_best_effort_combines_errors_and_can_be_retried(tmp_path: Path) -> None:
    runner = FakeRunner(fail_cleanup=True)
    session = make_session(tmp_path, runner)
    temporary_file = session.path / "temporary.txt"
    temporary_file.write_text("temporary", encoding="utf-8")
    nonempty = session.path / "nonempty"
    nonempty.mkdir()
    child = nonempty / "keep.txt"
    child.write_text("keep", encoding="utf-8")
    session.register_temporary_path(temporary_file)
    session.register_temporary_path(nonempty)
    session.register_build_results(tmp_path / "partial staging")

    with pytest.raises(ExportError) as raised:
        session.cleanup()

    message = str(raised.value)
    assert str(nonempty) in message
    assert "directory is not empty" in message
    assert "injected cache cleanup failure" in message
    assert not temporary_file.exists()
    assert child.is_file()
    assert session.temporary_paths == [nonempty]
    assert session.build_results_pending is True
    assert session.marker.is_file()

    child.unlink()
    runner.fail_cleanup = False
    session.cleanup()
    assert not nonempty.exists()
    assert session.temporary_paths == []
    assert session.build_results_pending is False


def test_session_error_and_cleanup_error_are_both_reported(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)

    with pytest.raises(ExportError) as raised:
        with conan_home_session(loaded, layout, UnixPlatform(), runner=FakeRunner()) as session:
            nonempty = session.path / "nonempty"
            nonempty.mkdir()
            (nonempty / "keep").write_text("keep", encoding="utf-8")
            session.register_temporary_path(nonempty)
            raise ExportError("original build failure")

    message = str(raised.value)
    assert "original build failure" in message
    assert "CONAN_HOME cleanup also failed" in message
    assert str(nonempty) in message


def test_failed_hook_cleanup_is_reconciled_on_reuse(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    loaded, first_layout = make_context(export_data, make_config_file, tmp_path)
    runner = FakeRunner()
    permanent_hook = first_layout.conan_home / "extensions" / "hooks" / "hook_conansnap_permanent.py"
    package = first_layout.conan_home / "p" / "saved" / "p" / "package.txt"
    original_unlink = Path.unlink
    failed = False

    with monkeypatch.context() as patch:
        with pytest.raises(ExportError, match="injected hook cleanup failure"):
            with conan_home_session(
                loaded, first_layout, UnixPlatform(), runner=runner
            ) as first_session:
                stale_hook = first_session.install_tracing_hook()
                permanent_hook.write_text("permanent", encoding="utf-8")
                package.parent.mkdir(parents=True)
                package.write_text("package", encoding="utf-8")

                def fail_hook_once(path: Path, *args: Any, **kwargs: Any) -> None:
                    nonlocal failed
                    if path == stale_hook and not failed:
                        failed = True
                        raise OSError("injected hook cleanup failure")
                    original_unlink(path, *args, **kwargs)

                patch.setattr(Path, "unlink", fail_hook_once)

        assert stale_hook.is_file()

    second_layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic-second")
    assert second_layout.export_id != first_layout.export_id
    with conan_home_session(loaded, second_layout, UnixPlatform(), runner=runner) as second_session:
        assert second_session.initialized_now is False
        assert not stale_hook.exists()
        current_hook = second_session.install_tracing_hook()
        assert current_hook != stale_hook

    assert not current_hook.exists()
    assert permanent_hook.read_text(encoding="utf-8") == "permanent"
    assert package.read_text(encoding="utf-8") == "package"
    assert second_session.marker.is_file()
    assert len(runner.calls) == 1


def test_temporary_paths_cannot_escape_through_symlinked_parents(tmp_path: Path) -> None:
    session = make_session(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.txt"
    victim.write_text("outside", encoding="utf-8")
    (session.path / "escape").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ExportError, match="outside home"):
        session.register_temporary_path(session.path / "escape" / "victim.txt")

    assert victim.read_text(encoding="utf-8") == "outside"


def test_cleanup_unlinks_replaced_temporary_symlink_without_touching_target(tmp_path: Path) -> None:
    session = make_session(tmp_path)
    temporary = session.path / "temporary"
    temporary.write_text("temporary", encoding="utf-8")
    session.register_temporary_path(temporary)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    temporary.unlink()
    temporary.symlink_to(outside)

    session.cleanup()

    assert not temporary.exists()
    assert outside.read_text(encoding="utf-8") == "outside"


def test_marker_alias_cannot_be_registered_for_cleanup(tmp_path: Path) -> None:
    session = make_session(tmp_path)
    alias = session.path / "marker-alias"
    alias.symlink_to(session.marker)

    with pytest.raises(ExportError, match="protected CONAN_HOME"):
        session.register_temporary_path(alias)

    assert session.marker.is_file()


def test_symlinked_marker_is_rejected_without_overwriting_target(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    layout.conan_home.mkdir(parents=True)
    outside = tmp_path / "outside-marker"
    outside.write_text("outside", encoding="utf-8")
    (layout.conan_home / "__conansnap_home__").symlink_to(outside)
    runner = FakeRunner()

    with pytest.raises(ExportError, match="must not be a symbolic link"):
        with conan_home_session(loaded, layout, UnixPlatform(), runner=runner):
            pass

    assert outside.read_text(encoding="utf-8") == "outside"
    assert runner.calls == []


def test_tracing_hook_cannot_escape_through_hooks_symlink(tmp_path: Path) -> None:
    session = make_session(tmp_path)
    outside = tmp_path / "outside-hooks"
    outside.mkdir()
    (session.path / "extensions").mkdir()
    (session.path / "extensions" / "hooks").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ExportError, match="outside home"):
        session.install_tracing_hook()

    assert list(outside.iterdir()) == []


def test_stale_exporter_hook_symlink_is_removed_without_touching_target(tmp_path: Path) -> None:
    session = make_session(tmp_path)
    hooks = session.path / "extensions" / "hooks"
    hooks.mkdir(parents=True)
    outside = tmp_path / "outside-hook.py"
    outside.write_text("outside", encoding="utf-8")
    stale = hooks / f"hook_conansnap_{'a' * 32}.py"
    stale.symlink_to(outside)

    session.reconcile_stale_hooks()

    assert not stale.exists()
    assert outside.read_text(encoding="utf-8") == "outside"
