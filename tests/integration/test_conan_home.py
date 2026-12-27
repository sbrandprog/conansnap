from pathlib import Path
from typing import Any

import pytest

from conansnap.conan.commands import ConanCommandRunner
from conansnap.conan.home import conan_home_session
from conansnap.config.loader import load_config
from conansnap.layout import ExportLayout
from conansnap.platforms.unix import UnixPlatform

pytestmark = pytest.mark.integration


def test_real_conan_config_install_uses_isolated_home(
    export_data: dict[str, Any], make_config_file: Any, tmp_path: Path
) -> None:
    config_source = tmp_path / "config-source"
    profile = config_source / "profiles" / "default"
    profile.parent.mkdir(parents=True)
    profile.write_text("[settings]\narch=x86_64\nos=Linux\n", encoding="utf-8")
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./config-source", "type": "dir"}],
    }
    loaded = load_config(make_config_file(export_data))
    layout = ExportLayout.create(loaded, temp_root=tmp_path / "automatic")

    with conan_home_session(loaded, layout, UnixPlatform(), runner=ConanCommandRunner()) as session:
        assert session.initialized_now is True
        assert session.marker.is_file()
        assert (session.path / "profiles" / "default").read_text(encoding="utf-8") == (
            "[settings]\narch=x86_64\nos=Linux\n"
        )
