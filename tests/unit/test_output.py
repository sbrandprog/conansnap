from pathlib import Path
from typing import Any

import pytest

import conansnap.output as output_module
from conansnap.config.loader import load_config
from conansnap.errors import ExportError, PreflightError
from conansnap.layout import ExportLayout
from conansnap.output import output_session, reset_output
from conansnap.platforms.unix import UnixPlatform


def make_context(data: dict[str, Any], make_config_file: Any, tmp_path: Path) -> tuple[Any, Any]:
    loaded = load_config(make_config_file(data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")
    return loaded, layout


def test_output_is_reset_and_partial_result_is_preserved_after_error(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    layout.output.mkdir(parents=True)
    (layout.output / "old-file").write_text("old", encoding="utf-8")
    platform = UnixPlatform()

    with pytest.raises(RuntimeError, match="failure"):
        with output_session(loaded, layout, platform, user_home=tmp_path / "user-home") as output:
            assert not (output / "old-file").exists()
            assert list(output.iterdir()) == []
            (output / "partial-file").write_text("partial", encoding="utf-8")
            raise RuntimeError("failure")

    assert (layout.output / "partial-file").read_text(encoding="utf-8") == "partial"
    lock = platform.lock_for(layout.output)
    lock.acquire()
    lock.release()


def test_preflight_error_preserves_existing_output(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    export_data["project"]["source_root"] = "./output"
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    layout.output.mkdir(parents=True)
    original = layout.output / "valuable-file"
    original.write_text("keep", encoding="utf-8")

    with pytest.raises(PreflightError):
        with output_session(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home"):
            pass

    assert original.read_text(encoding="utf-8") == "keep"


def test_output_file_is_replaced_with_directory(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    layout.output.parent.mkdir(parents=True)
    layout.output.write_text("old", encoding="utf-8")

    with output_session(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home") as output:
        assert output.is_dir()


def test_preflight_is_repeated_under_output_lock(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    calls = 0
    original = output_module.validate_preflight

    def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(output_module, "validate_preflight", counted)

    with output_session(loaded, layout, UnixPlatform(), user_home=tmp_path / "user-home"):
        pass

    assert calls == 2


def test_lock_error_does_not_modify_output(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    layout.output.mkdir(parents=True)
    original = layout.output / "file"
    original.write_text("keep", encoding="utf-8")
    platform = UnixPlatform()
    held_lock = platform.lock_for(layout.output)
    held_lock.acquire()
    try:
        with pytest.raises(ExportError, match="Failed to acquire lock"):
            with output_session(loaded, layout, platform, user_home=tmp_path / "user-home"):
                pass
    finally:
        held_lock.release()

    assert original.read_text(encoding="utf-8") == "keep"


def test_second_preflight_error_preserves_output_and_releases_lock(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    layout.output.mkdir(parents=True)
    original = layout.output / "file"
    original.write_text("keep", encoding="utf-8")
    platform = UnixPlatform()
    calls = 0
    original_validate = output_module.validate_preflight

    def fail_second(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise PreflightError("changed paths")
        return original_validate(*args, **kwargs)

    monkeypatch.setattr(output_module, "validate_preflight", fail_second)

    with pytest.raises(PreflightError, match="changed paths"):
        with output_session(loaded, layout, platform, user_home=tmp_path / "user-home"):
            pass

    assert original.read_text(encoding="utf-8") == "keep"
    lock = platform.lock_for(layout.output)
    lock.acquire()
    lock.release()


def test_output_body_and_lock_release_errors_are_both_reported(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    platform = UnixPlatform()
    original_lock_for = platform.lock_for

    class FailingReleaseLock:
        def __init__(self) -> None:
            self.delegate = original_lock_for(layout.output)

        def acquire(self) -> None:
            self.delegate.acquire()

        def release(self) -> None:
            self.delegate.release()
            raise OSError("unlock failed")

    monkeypatch.setattr(platform, "lock_for", lambda path: FailingReleaseLock())

    with pytest.raises(ExportError) as error:
        with output_session(loaded, layout, platform, user_home=tmp_path / "user-home"):
            raise RuntimeError("primary failure")

    message = str(error.value)
    assert "primary failure" in message
    assert "unlock failed" in message
    assert layout.output.is_dir()


def test_reset_output_unlink_failure_does_not_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "snapshot"
    output.write_text("keep", encoding="utf-8")
    calls: list[Path] = []

    def fail_unlink(path: Path, *args: Any, **kwargs: Any) -> None:
        calls.append(path)
        raise OSError("unlink denied")

    monkeypatch.setattr(Path, "unlink", fail_unlink)

    with pytest.raises(ExportError, match="unlink denied"):
        reset_output(output)

    assert output.read_text(encoding="utf-8") == "keep"
    assert calls == [output]


def test_reset_output_rmtree_failure_does_not_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "snapshot"
    output.mkdir()
    sentinel = output / "keep"
    sentinel.write_text("keep", encoding="utf-8")
    calls: list[Path] = []

    def fail_rmtree(path: Path) -> None:
        calls.append(path)
        raise OSError("rmtree denied")

    monkeypatch.setattr(output_module.shutil, "rmtree", fail_rmtree)

    with pytest.raises(ExportError, match="rmtree denied"):
        reset_output(output)

    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert calls == [output]


def test_reset_output_mkdir_failure_does_not_delete_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "snapshot"
    output.mkdir()
    removals: list[Path] = []
    creations: list[Path] = []
    original_rmtree = output_module.shutil.rmtree

    def tracked_rmtree(path: Path) -> None:
        removals.append(path)
        original_rmtree(path)

    def fail_mkdir(path: Path, *args: Any, **kwargs: Any) -> None:
        creations.append(path)
        raise OSError("mkdir denied")

    monkeypatch.setattr(output_module.shutil, "rmtree", tracked_rmtree)
    monkeypatch.setattr(Path, "mkdir", fail_mkdir)

    with pytest.raises(ExportError, match="mkdir denied"):
        reset_output(output)

    assert removals == [output]
    assert creations == [output]
    assert not output.exists()


def test_output_symlink_reset_preserves_canonical_lock_identity(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    loaded, layout = make_context(export_data, make_config_file, tmp_path)
    target = tmp_path / "canonical-output"
    target.mkdir()
    (target / "old").write_text("old", encoding="utf-8")
    layout.output.parent.mkdir(parents=True)
    layout.output.symlink_to(target, target_is_directory=True)
    platform = UnixPlatform()

    with output_session(loaded, layout, platform, user_home=tmp_path / "user-home") as output:
        assert output == target
        assert layout.output.is_symlink()
        assert not (target / "old").exists()
        (output / "current").write_text("current", encoding="utf-8")
        for path in (layout.output, target):
            with pytest.raises(ExportError, match="Failed to acquire lock"):
                platform.lock_for(path).acquire()

    assert layout.output.is_symlink()
    assert (target / "current").read_text(encoding="utf-8") == "current"
    for path in (layout.output, target):
        lock = platform.lock_for(path)
        lock.acquire()
        lock.release()
