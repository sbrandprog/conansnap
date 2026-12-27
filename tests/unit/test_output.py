from pathlib import Path
from typing import Any

import pytest

import conansnap.output as output_module
from conansnap.config.loader import load_config
from conansnap.errors import ExportError, PreflightError
from conansnap.layout import ExportLayout
from conansnap.output import output_session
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
