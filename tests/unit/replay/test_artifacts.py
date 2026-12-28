from pathlib import Path

import pytest

from conansnap.errors import ExportError
from conansnap.model.capture import RawCapture
from conansnap.model.graph import NodeContext
from conansnap.model.trace import CommandOperation
from conansnap.replay.artifacts import command_kind, validate_cpack_results


def operation(command: str, return_code: int = 0, ignore_errors: bool = False) -> CommandOperation:
    return CommandOperation(
        operation_id="op-1",
        sequence=1,
        node=NodeContext("main", None, "host", None, None, None, None, None, True),
        phase="build",
        command=command,
        cwd="/build",
        environment={},
        shell=True,
        scope="build",
        ignore_errors=ignore_errors,
        quiet=False,
        return_code=return_code,
    )


@pytest.mark.parametrize(
    ("command", "kind"),
    [
        ("cmake -S source -B build", "configure"),
        ("cmake --build build --target package", "cpack"),
        ("cmake --build build --target=package", "cpack"),
        ("cpack -G TGZ", "cpack"),
        ("/usr/bin/cpack -G ZIP", "cpack"),
        ("cmake --install build", "install"),
        ("cmake --build build --target install", "install"),
        ("cmake --build build --target all", "other"),
        ("cmake -E touch file", "other"),
        ("cmake -P script.cmake", "other"),
        ("cmake --version", "other"),
        ("custom --arg value", "other"),
    ],
)
def test_command_kind(command: str, kind: str) -> None:
    assert command_kind(operation(command)) == kind


@pytest.mark.parametrize("ignore_errors", [False, True])
def test_nonzero_main_cpack_result_is_export_error(
    tmp_path: Path, ignore_errors: bool
) -> None:
    cpack = operation(
        "cmake --build build --target package", return_code=7, ignore_errors=ignore_errors
    )
    capture = RawCapture(
        staging_root=tmp_path,
        operations=(cpack,),
        phase_events=(),
        sources={},
        generated={},
        graph_path=tmp_path / "graph.json",
        build_order_path=tmp_path / "order.json",
        lockfile_path=tmp_path / "conan.lock",
    )

    with pytest.raises(ExportError, match="Mandatory CPack command failed"):
        validate_cpack_results(capture)
