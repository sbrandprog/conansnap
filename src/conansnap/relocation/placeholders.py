from enum import StrEnum


class RootKind(StrEnum):
    SNAPSHOT = "snapshot"
    EXTERNAL = "external"
    FORBIDDEN = "forbidden"


def snapshot_placeholder(identifier: str) -> str:
    return f"@@SNAPSHOT_ROOT:{identifier}@@"


def external_root_placeholder(identifier: str) -> str:
    return f"@@SNAPSHOT_EXTERNAL_ROOT:{identifier}@@"


def external_executable_placeholder(basename: str) -> str:
    return f"@@SNAPSHOT_EXTERNAL_EXECUTABLE:{basename}@@"
