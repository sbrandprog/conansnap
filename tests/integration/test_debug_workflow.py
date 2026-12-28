from pathlib import Path
from typing import Any

import pytest

from conansnap.config.loader import load_config
from conansnap.errors import ExportError
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform
from conansnap.workflow import run_export

pytestmark = pytest.mark.integration


def test_debug_creation_failure_happens_before_output_and_source_build(
    config_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
) -> None:
    config_data["debug"] = {"enabled": True}
    config_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    loaded = load_config(make_config_file(config_data))
    layout = ExportLayout.create(
        loaded,
        temp_root=tmp_path / "temporary",
        platform=UnixPlatform(),
    )
    layout.debug_base.write_text("blocked", encoding="utf-8")
    layout.output.mkdir()
    sentinel = layout.output / "sentinel.txt"
    sentinel.write_text("keep", encoding="utf-8")

    with pytest.raises(ExportError, match="Failed to create debug directory"):
        run_export(loaded, layout, UnixPlatform())

    assert layout.debug_base.read_text(encoding="utf-8") == "blocked"
    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert not layout.staging.exists()
    assert not layout.conan_home.exists()
