import io
import stat
import subprocess
import tarfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from conansnap.model.graph import NodeContext
from conansnap.model.replay import (
    ArtifactPlan,
    ReplayCommand,
    ReplayFileOperation,
    ReplayGeneratedFile,
    ReplayNode,
    ReplayPhase,
    ReplayPlan,
    ReplayPreparation,
    SnapshotRootMapping,
)
from conansnap.snapshot.writer import write_snapshot

pytestmark = pytest.mark.integration

SRC = "@@SNAPSHOT_ROOT:main-source@@"
BLD = "@@SNAPSHOT_ROOT:main-build@@"
GEN = "@@SNAPSHOT_ROOT:main-generators@@"
PKG = "@@SNAPSHOT_ROOT:main-package@@"


def make_plan(
    tmp_path: Path,
    operations: tuple[ReplayFileOperation | ReplayCommand, ...],
) -> ReplayPlan:
    capture_root = tmp_path / "capture"
    frozen = capture_root / "sources" / "main"
    generated = capture_root / "replay" / "generated" / "main"
    frozen.mkdir(parents=True)
    generated.mkdir(parents=True)
    (frozen / "source.txt").write_text("hello world\n", encoding="utf-8")
    (frozen / "skip.tmp").write_text("skip\n", encoding="utf-8")
    (frozen / "patchme.txt").write_text("old\n", encoding="utf-8")
    (frozen / "nested").mkdir()
    (frozen / "nested" / "nested.txt").write_text("nested\n", encoding="utf-8")
    with zipfile.ZipFile(frozen / "archive.zip", "w") as archive:
        archive.writestr("top/file.txt", "zipped\n")
    with tarfile.open(frozen / "archive.tar.gz", "w:gz") as archive:
        data = b"tarred\n"
        info = tarfile.TarInfo("top/file2.txt")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    (generated / "toolchain.cmake").write_text("set(CONANSNAP 1)\n", encoding="utf-8")
    node = NodeContext(
        reference="main/1.0",
        package_id=None,
        context="host",
        recipe_folder=str(tmp_path / "original"),
        source_folder=str(tmp_path / "original"),
        build_folder=str(tmp_path / "original-build"),
        generators_folder=str(tmp_path / "original-generators"),
        package_folder=str(tmp_path / "original-package"),
        consumer=True,
    )
    mappings = (
        SnapshotRootMapping("main-source", tmp_path / "original", PurePosixPath("work/main/source")),
        SnapshotRootMapping(
            "main-build", tmp_path / "original-build", PurePosixPath("work/main/build")
        ),
        SnapshotRootMapping(
            "main-generators",
            tmp_path / "original-generators",
            PurePosixPath("work/main/generators"),
        ),
        SnapshotRootMapping(
            "main-package",
            tmp_path / "original-package",
            PurePosixPath("work/main/package"),
        ),
        SnapshotRootMapping("out-install", tmp_path / "out-install", PurePosixPath("out/install")),
        SnapshotRootMapping(
            "out-artifact", tmp_path / "out-artifact", PurePosixPath("out/artifact")
        ),
    )
    return ReplayPlan(
        derived_root=capture_root / "replay",
        snapshot_roots=mappings,
        external_roots=(),
        nodes={
            "main": ReplayNode(
                node=node,
                frozen_source=frozen,
                generated_source=generated,
                generated_text_files=(
                    ReplayGeneratedFile(PurePosixPath("toolchain.cmake"), "cmake"),
                ),
                root_ids={
                    "source": "main-source",
                    "build": "main-build",
                    "generators": "main-generators",
                    "package": "main-package",
                },
            )
        },
        preparations=(ReplayPreparation("main", "main-source", "main-generators"),),
        phases=(ReplayPhase("main", "build", operations),),
        system_path="/usr/local/bin:/usr/bin:/bin",
        artifacts=ArtifactPlan(("*.tar.gz",), (BLD,)),
    )


def file_op(api: str, parameters: dict[str, Any]) -> ReplayFileOperation:
    return ReplayFileOperation(
        original_operation_id=f"op-{api}",
        api=api,
        cwd=BLD,
        parameters=parameters,
    )


def artifact_command() -> ReplayCommand:
    return ReplayCommand(
        original_operation_id="op-artifact",
        command=f'printf package > "{BLD}/demo.tar.gz"',
        cwd=BLD,
        environment={"PATH": "/usr/bin:/bin"},
        shell=True,
        scope="build",
        ignore_errors=False,
        quiet=False,
        return_code=0,
    )


def run_snapshot(snapshot: Path, caller: Path) -> subprocess.CompletedProcess[str]:
    caller.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        ["/bin/bash", str(snapshot / "build.sh")],
        cwd=caller,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_all_supported_file_operations_replay_and_reset(tmp_path: Path) -> None:
    patch = b"--- a/patchme.txt\n+++ b/patchme.txt\n@@ -1 +1 @@\n-old\n+new\n"
    operations: tuple[ReplayFileOperation | ReplayCommand, ...] = (
        file_op(
            "pathlib.mkdir",
            {"path": f"{BLD}/created", "mode": 0o755, "parents": True, "exist_ok": False},
        ),
        file_op("conan.mkdir", {"path": f"{BLD}/conan-dir"}),
        file_op(
            "conan.save",
            {
                "path": f"{BLD}/saved.txt",
                "content": "alpha beta\n",
                "content_hex": b"alpha beta\n".hex(),
                "append": False,
                "encoding": "utf-8",
            },
        ),
        file_op(
            "conan.save",
            {
                "path": f"{BLD}/saved.txt",
                "content": "gamma\n",
                "content_hex": b"gamma\n".hex(),
                "append": True,
                "encoding": "utf-8",
            },
        ),
        file_op(
            "conan.replace_in_file",
            {
                "file_path": f"{BLD}/saved.txt",
                "search": "alpha",
                "replace": "ALPHA",
                "strict": True,
                "encoding": "utf-8",
                "regex": False,
                "flags": 8,
            },
        ),
        file_op(
            "conan.replace_in_file",
            {
                "file_path": f"{BLD}/saved.txt",
                "search": r"(\w+) beta",
                "replace": r"first=\1",
                "strict": True,
                "encoding": "utf-8",
                "regex": True,
                "flags": 8,
            },
        ),
        file_op(
            "pathlib.write_text",
            {
                "path": f"{BLD}/global.txt",
                "content": "alpha 1\nbeta 2\n",
                "content_hex": b"alpha 1\nbeta 2\n".hex(),
                "encoding": "utf-8",
                "errors": "strict",
                "newline": None,
            },
        ),
        file_op(
            "conan.replace_in_file",
            {
                "file_path": f"{BLD}/global.txt",
                "search": r"(?m)^beta",
                "replace": "BETA",
                "strict": True,
                "encoding": "utf-8",
                "regex": True,
                "flags": 8,
            },
        ),
        file_op(
            "pathlib.write_text",
            {
                "path": f"{BLD}/placeholder.txt",
                "content": f"root={BLD}/here\n",
                "content_hex": "",
                "encoding": "utf-8",
                "errors": "strict",
                "newline": None,
            },
        ),
        file_op("pathlib.write_bytes", {"path": f"{BLD}/bin.dat", "content_hex": "00ff410a"}),
        file_op("pathlib.touch", {"path": f"{BLD}/touched", "mode": 0o600, "exist_ok": True}),
        file_op("pathlib.rename", {"path": f"{BLD}/touched", "target": f"{BLD}/touched2"}),
        file_op("pathlib.replace", {"path": f"{BLD}/touched2", "target": f"{BLD}/touched3"}),
        file_op("pathlib.unlink", {"path": f"{BLD}/touched3", "missing_ok": False}),
        file_op(
            "pathlib.mkdir",
            {"path": f"{BLD}/tempdir", "mode": 0o755, "parents": False, "exist_ok": False},
        ),
        file_op("pathlib.rmdir", {"path": f"{BLD}/tempdir"}),
        file_op(
            "conan.copy",
            {
                "pattern": ["*.txt", "*.tmp"],
                "src": SRC,
                "dst": f"{BLD}/copied",
                "keep_path": True,
                "excludes": ["skip.tmp"],
                "ignore_case": True,
                "overwrite_equal": False,
            },
        ),
        file_op(
            "conan.save",
            {
                "path": f"{BLD}/copied/remove.tmp",
                "content": "x",
                "content_hex": "78",
                "append": False,
                "encoding": "utf-8",
            },
        ),
        file_op(
            "conan.save",
            {
                "path": f"{BLD}/copied/keep.tmp",
                "content": "y",
                "content_hex": "79",
                "append": False,
                "encoding": "utf-8",
            },
        ),
        file_op("conan.rename", {"src": f"{BLD}/copied/source.txt", "dst": f"{BLD}/copied/renamed.txt"}),
        file_op(
            "conan.rm",
            {
                "pattern": "*.tmp",
                "folder": f"{BLD}/copied",
                "recursive": True,
                "excludes": ["keep.tmp"],
            },
        ),
        file_op("conan.mkdir", {"path": f"{BLD}/rmdir-target"}),
        file_op(
            "conan.save",
            {
                "path": f"{BLD}/rmdir-target/file.txt",
                "content": "inside",
                "content_hex": b"inside".hex(),
                "append": False,
                "encoding": "utf-8",
            },
        ),
        file_op("conan.rmdir", {"path": f"{BLD}/rmdir-target"}),
        file_op(
            "conan.unzip",
            {
                "filename": f"{SRC}/archive.zip",
                "destination": f"{BLD}/unzipped",
                "keep_permissions": False,
                "pattern": None,
                "strip_root": True,
                "extract_filter": None,
                "excludes": [],
            },
        ),
        file_op(
            "conan.untargz",
            {
                "filename": f"{SRC}/archive.tar.gz",
                "destination": f"{BLD}/untarred",
                "pattern": None,
                "strip_root": True,
                "extract_filter": None,
                "excludes": [],
            },
        ),
        file_op(
            "conan.patch",
            {
                "root": SRC,
                "patch_file": None,
                "patch_string": None,
                "patch_content_hex": patch.hex(),
                "strip": 1,
                "fuzz": False,
            },
        ),
        file_op("os.mkdir", {"path": f"{BLD}/osdir", "mode": 0o700}),
        file_op(
            "os.makedirs",
            {"path": f"{BLD}/osdirs/a/b", "mode": 0o755, "exist_ok": False},
        ),
        file_op("os.rename", {"src": f"{BLD}/osdir", "dst": f"{BLD}/osdir-renamed"}),
        file_op("os.replace", {"src": f"{BLD}/osdir-renamed", "dst": f"{BLD}/osdir-replaced"}),
        file_op("os.rmdir", {"path": f"{BLD}/osdir-replaced"}),
        file_op("os.removedirs", {"path": f"{BLD}/osdirs/a/b"}),
        file_op("os.chmod", {"path": f"{BLD}/saved.txt", "mode": 0o640, "follow_symlinks": True}),
        file_op("os.truncate", {"path": f"{BLD}/bin.dat", "length": 2}),
        file_op(
            "os.utime",
            {
                "path": f"{BLD}/saved.txt",
                "atime_ns": 1700000000123456789,
                "mtime_ns": 1700000001123456789,
                "follow_symlinks": True,
            },
        ),
        file_op(
            "conan.save",
            {
                "path": f"{BLD}/remove-me.txt",
                "content": "r",
                "content_hex": "72",
                "append": False,
                "encoding": "utf-8",
            },
        ),
        file_op("os.remove", {"path": f"{BLD}/remove-me.txt"}),
        file_op(
            "conan.save",
            {
                "path": f"{BLD}/unlink-me.txt",
                "content": "u",
                "content_hex": "75",
                "append": False,
                "encoding": "utf-8",
            },
        ),
        file_op("os.unlink", {"path": f"{BLD}/unlink-me.txt"}),
        file_op(
            "shutil.copyfile",
            {"src": f"{BLD}/saved.txt", "dst": f"{BLD}/copyfile.txt", "follow_symlinks": True},
        ),
        file_op(
            "shutil.copy",
            {"src": f"{BLD}/saved.txt", "dst": f"{BLD}/copy.txt", "follow_symlinks": True},
        ),
        file_op(
            "shutil.copy2",
            {"src": f"{BLD}/saved.txt", "dst": f"{BLD}/copy2.txt", "follow_symlinks": True},
        ),
        file_op(
            "shutil.copymode",
            {"src": f"{BLD}/saved.txt", "dst": f"{BLD}/copyfile.txt", "follow_symlinks": True},
        ),
        file_op(
            "shutil.copystat",
            {"src": f"{BLD}/saved.txt", "dst": f"{BLD}/copyfile.txt", "follow_symlinks": True},
        ),
        file_op(
            "shutil.copytree",
            {
                "src": f"{BLD}/copied",
                "dst": f"{BLD}/tree",
                "symlinks": False,
                "ignore_dangling_symlinks": False,
                "dirs_exist_ok": False,
                "copy_function": "copy2",
            },
        ),
        file_op(
            "shutil.move",
            {
                "src": f"{BLD}/tree/renamed.txt",
                "dst": f"{BLD}/moved.txt",
                "copy_function": "copy2",
            },
        ),
        file_op("shutil.rmtree", {"path": f"{BLD}/tree", "ignore_errors": False}),
        artifact_command(),
    )
    plan = make_plan(tmp_path, operations)
    snapshot = write_snapshot(plan, tmp_path / "snapshot with space")
    caller = tmp_path / "caller"

    first = run_snapshot(snapshot, caller)
    assert first.returncode == 0, first.stderr

    build = snapshot / "work/main/build"
    source = snapshot / "work/main/source"
    assert (build / "created").is_dir()
    assert (build / "conan-dir").is_dir()
    assert (build / "saved.txt").read_text(encoding="utf-8") == "first=ALPHA\ngamma\n"
    assert (build / "global.txt").read_text(encoding="utf-8") == "alpha 1\nBETA 2\n"
    assert (build / "placeholder.txt").read_text(encoding="utf-8") == f"root={build}/here\n"
    assert (build / "bin.dat").read_bytes() == b"\x00\xff"
    assert (build / "touched3").exists() is False
    assert stat.S_IMODE((build / "saved.txt").stat().st_mode) == 0o640
    assert abs((build / "saved.txt").stat().st_mtime_ns - 1700000001123456789) < 1_000_000
    assert (build / "copied/renamed.txt").read_text(encoding="utf-8") == "hello world\n"
    assert (build / "copied/nested/nested.txt").read_text(encoding="utf-8") == "nested\n"
    assert not (build / "copied/skip.tmp").exists()
    assert not (build / "copied/remove.tmp").exists()
    assert (build / "copied/keep.tmp").read_text(encoding="utf-8") == "y"
    assert not (build / "rmdir-target").exists()
    assert (build / "unzipped/file.txt").read_text(encoding="utf-8") == "zipped\n"
    assert (build / "untarred/file2.txt").read_text(encoding="utf-8") == "tarred\n"
    assert (source / "patchme.txt").read_text(encoding="utf-8") == "new\n"
    assert (source / "source.txt").read_text(encoding="utf-8") == "hello world\n"
    assert not (build / "osdir-replaced").exists()
    assert not (build / "osdirs").exists()
    assert not (build / "remove-me.txt").exists()
    assert not (build / "unlink-me.txt").exists()
    assert (build / "copyfile.txt").read_bytes() == b"first=ALPHA\ngamma\n"
    assert (build / "copy.txt").exists()
    assert (build / "copy2.txt").exists()
    assert (build / "moved.txt").read_text(encoding="utf-8") == "hello world\n"
    assert not (build / "tree").exists()
    assert (snapshot / "out/artifact/demo.tar.gz").read_bytes() == b"package"

    (build / "stale.txt").write_text("stale", encoding="utf-8")
    second = run_snapshot(snapshot, caller)
    assert second.returncode == 0, second.stderr
    assert not (build / "stale.txt").exists()
    assert (build / "saved.txt").read_text(encoding="utf-8") == "first=ALPHA\ngamma\n"
    assert (source / "patchme.txt").read_text(encoding="utf-8") == "new\n"


def test_failed_file_operation_stops_replay(tmp_path: Path) -> None:
    plan = make_plan(
        tmp_path,
        (
            file_op("pathlib.unlink", {"path": f"{BLD}/missing", "missing_ok": False}),
            artifact_command(),
        ),
    )
    snapshot = write_snapshot(plan, tmp_path / "snapshot")

    completed = run_snapshot(snapshot, tmp_path / "caller")

    assert completed.returncode != 0
    assert "op-pathlib.unlink" in completed.stderr
    assert not (snapshot / "out/artifact/demo.tar.gz").exists()
