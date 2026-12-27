from pathlib import Path
from typing import Any

import pytest
import yaml


@pytest.fixture
def config_data() -> dict[str, Any]:
    return {
        "version": 1,
        "project": {"recipe": "./conanfile.py"},
        "output": "./snapshot",
        "conan": {
            "lockfile": "./conan.lock",
            "profiles": {"host": "default", "build": None},
        },
        "conan_home": {"config_install": [{"source": "./conan-config", "type": "dir"}]},
        "artifacts": {"globs": ["*.tar.gz", "*.zip"]},
    }


@pytest.fixture
def export_data(config_data: dict[str, Any]) -> dict[str, Any]:
    config_data["project"] = {
        "recipe": "./project/conanfile.py",
        "source_root": "./project",
    }
    config_data["output"] = "./output/snapshot"
    return config_data


@pytest.fixture
def make_config_file(tmp_path: Path):
    def make(data: Any, name: str = "conansnap.yaml") -> Path:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return path

    return make
