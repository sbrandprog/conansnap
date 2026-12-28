import os
from pathlib import Path

from conansnap.platforms.base import PlatformAdapter
from conansnap.relocation.roots import RootRegistry
from conansnap.relocation.text import relocate_plain_text


def relocate_recorded_path(
    value: str,
    registry: RootRegistry,
    platform: PlatformAdapter,
    preferred_node_id: str | None = None,
) -> str:
    elements: list[str] = []
    for element in value.split(os.pathsep):
        if not element:
            continue
        path = Path(element)
        if not path.is_absolute():
            elements.append(element)
            continue
        located = registry.locate(path, preferred_node_id=preferred_node_id)
        if located is not None:
            elements.append(located.value)
    elements.extend(path.as_posix() for path in platform.system_path())
    return os.pathsep.join(elements)


def replay_environment(
    recorded: dict[str, str],
    registry: RootRegistry,
    platform: PlatformAdapter,
    preferred_node_id: str | None = None,
) -> dict[str, str]:
    environment: dict[str, str] = {}
    for name, value in recorded.items():
        if name in {"CONAN_HOME", "PWD"}:
            continue
        if name == "PATH":
            environment[name] = relocate_recorded_path(
                value, registry, platform, preferred_node_id
            )
        else:
            environment[name] = relocate_plain_text(
                value, registry, preferred_node_id
            )
    return environment
