import os
from pathlib import Path, PurePosixPath

from conansnap.platforms.unix import UnixPlatform
from conansnap.relocation.roots import RootRegistry
from conansnap.replay.environment import replay_environment


def test_environment_rebuilds_path_and_drops_conan_home_and_pwd(tmp_path: Path) -> None:
    source = tmp_path / "source"
    external = tmp_path / "external"
    registry = RootRegistry()
    registry.add_snapshot("source", source, PurePosixPath("work/source"))
    registry.add_external("external", external)

    environment = replay_environment(
        {
            "CONAN_HOME": str(tmp_path / "home"),
            "PWD": str(tmp_path / "old"),
            "VALUE": str(source / "file"),
            "PATH": os.pathsep.join(
                [
                    str(source / "bin"),
                    str(external / "bin"),
                    str(tmp_path / "host-bin"),
                    "relative-bin",
                    "/usr/bin",
                ]
            ),
        },
        registry,
        UnixPlatform(),
    )

    assert "CONAN_HOME" not in environment
    assert "PWD" not in environment
    assert environment["VALUE"] == "@@SNAPSHOT_ROOT:source@@/file"
    assert environment["PATH"] == os.pathsep.join(
        [
            "@@SNAPSHOT_ROOT:source@@/bin",
            "@@SNAPSHOT_EXTERNAL_ROOT:external@@/bin",
            "relative-bin",
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
        ]
    )
