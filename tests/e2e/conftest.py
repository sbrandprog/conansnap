import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def uvx_export() -> Callable[..., subprocess.CompletedProcess[str]]:
    def run(
        config: Path,
        cwd: Path,
        *,
        timeout: int = 300,
        environment: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        selected = os.environ.copy() if environment is None else environment.copy()
        for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
            selected.pop(name, None)
        selected["PYTHONNOUSERSITE"] = "1"
        repository = Path(__file__).parents[2]
        return subprocess.run(
            [
                "uvx",
                "--no-cache",
                "--from",
                str(repository),
                "conansnap",
                "--config",
                str(config),
            ],
            cwd=cwd,
            env=selected,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=timeout,
        )

    return run
