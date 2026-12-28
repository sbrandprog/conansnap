import os
from pathlib import Path

from conansnap.platforms.base import PlatformAdapter


def verification_environment(platform: PlatformAdapter, conan_home: Path) -> dict[str, str]:
    environment = platform.baseline_environment()
    environment.pop("PATH", None)
    environment.pop("CONAN_HOME", None)
    environment["PATH"] = os.pathsep.join(path.as_posix() for path in platform.system_path())
    environment["CONAN_HOME"] = str(conan_home)
    return environment
