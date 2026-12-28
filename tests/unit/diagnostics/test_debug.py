from pathlib import Path
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.diagnostics.debug import (
    open_child_action_log,
    open_debug_session,
    write_child_debug_context,
)
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform


def make_layout(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    *,
    debug: bool,
) -> tuple[Any, ExportLayout]:
    config_data["debug"] = {"enabled": debug}
    loaded = load_config(make_config_file(config_data))
    layout = ExportLayout.create(
        loaded,
        temp_root=tmp_path / "temporary",
        platform=UnixPlatform(),
    )
    return loaded, layout


def test_debug_disabled_creates_nothing(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        config_data, make_config_file, tmp_path, debug=False
    )

    with open_debug_session(loaded, layout, UnixPlatform()) as debug:
        debug.log_started(loaded, layout, UnixPlatform())
        debug.log_finished(True, 0.1)

    assert debug.enabled is False
    assert layout.debug_root is None
    assert not layout.debug_base.exists()


def test_debug_enabled_creates_bundle_and_logs_config_and_versions(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        config_data, make_config_file, tmp_path, debug=True
    )
    assert layout.debug_root is not None
    assert layout.verify_root.parent == layout.debug_root
    assert " " in str(layout.verify_root)
    assert not layout.debug_root.exists()

    with open_debug_session(loaded, layout, UnixPlatform()) as debug:
        debug.log_started(loaded, layout, UnixPlatform())
        debug.log_finished(True, 0.25)
        log_path = debug.action_log.path
        assert log_path is not None
        dest = layout.debug_root / "marker.txt"
        dest.write_text("marker", encoding="utf-8")

    content = log_path.read_text(encoding="utf-8")
    assert layout.debug_root is not None
    assert dest.read_text(encoding="utf-8") == "marker"
    assert "Effective configuration:" in content
    assert "Runtime versions:" in content
    assert "conansnap=" in content
    assert "python=" in content
    assert "conan=" in content
    assert "Export finished: status=success" in content
    assert layout.debug_root.is_dir()


def test_debug_creation_failure_is_reported_and_keeps_existing_input(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        config_data, make_config_file, tmp_path, debug=True
    )
    layout.debug_base.write_text("file blocking debug base", encoding="utf-8")

    with pytest.raises(ExportError, match="Failed to create debug directory"):
        with open_debug_session(loaded, layout, UnixPlatform()):
            pass

    assert layout.debug_base.read_text(encoding="utf-8") == "file blocking debug base"


def test_child_debug_context_appends_to_parent_action_log(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    loaded, layout = make_layout(
        config_data, make_config_file, tmp_path, debug=True
    )
    staging = tmp_path / "staging"
    staging.mkdir()
    parent_content_after: str = ""
    with open_debug_session(loaded, layout, UnixPlatform()) as debug:
        write_child_debug_context(staging)
        child = open_child_action_log(staging)
        try:
            child.event("CHILD", "event from wrapper", node="node-1", phase="build")
        finally:
            child.close()
        assert debug.action_log.path is not None
        parent_content_after = debug.action_log.path.read_text(encoding="utf-8")
    assert "[CHILD] event from wrapper" in parent_content_after
    assert "export=" in parent_content_after
