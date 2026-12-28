import json
import os
import shlex
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.e2e

EXPECTED_APIS = (
    "conan.copy",
    "conan.save",
    "conan.rename",
    "conan.replace_in_file",
    "conan.patch",
    "conan.replace_prefix_in_pc_file",
    "conan.mkdir",
    "conan.rm",
    "conan.rmdir",
    "conan.unzip",
    "conan.untargz",
    "pathlib.write_text",
    "pathlib.write_bytes",
    "pathlib.touch",
    "pathlib.mkdir",
    "pathlib.rename",
    "pathlib.replace",
    "pathlib.unlink",
    "pathlib.rmdir",
    "os.remove",
    "os.unlink",
    "os.rename",
    "os.replace",
    "os.mkdir",
    "os.makedirs",
    "os.rmdir",
    "os.removedirs",
    "os.chmod",
    "os.chown",
    "os.truncate",
    "os.utime",
    "shutil.copy",
    "shutil.copy2",
    "shutil.copyfile",
    "shutil.copytree",
    "shutil.copymode",
    "shutil.copystat",
    "shutil.move",
    "shutil.rmtree",
    "shutil.chown",
)


def assert_file_results(snapshot_copy: Path, replace_prefix_recorded: bool) -> None:
    renamed = next((snapshot_copy / "work/main").rglob("renamed.txt"))
    build = renamed.parent
    source = next((snapshot_copy / "work/main").rglob("patch-target.txt")).parent
    assert (build / "conan-copied/copy-source.txt").read_text(encoding="utf-8") == (
        "copied source\n"
    )
    assert not (build / "conan-copied/copy-skip.tmp").exists()
    renamed = build / "renamed.txt"
    assert renamed.read_text(encoding="utf-8") == "ALPHA beta\n"
    assert stat.S_IMODE(renamed.stat().st_mode) == 0o640
    assert renamed.stat().st_uid == os.getuid()
    assert renamed.stat().st_gid == os.getgid()
    assert (source / "patch-target.txt").read_text(encoding="utf-8") == "patched\n"
    pc_lines = (build / "package.pc").read_text(encoding="utf-8").splitlines()
    if replace_prefix_recorded:
        assert pc_lines == [f"prefix={build}/pc prefix", "libdir=${prefix}/lib"]
    else:
        assert pc_lines == ["prefix=/original/prefix", "libdir=${prefix}/lib"]
    assert not (build / "conan-rm/drop.tmp").exists()
    assert (build / "conan-rm/keep.tmp").read_text(encoding="utf-8") == "keep"
    assert (build / "conan-rm/keep.txt").read_text(encoding="utf-8") == "keep"
    assert not (source / "conan-remove-tree").exists()
    assert (build / "unzipped/zipped.txt").read_text(encoding="utf-8") == "from zip\n"
    assert (build / "untarred/tarred.txt").read_text(encoding="utf-8") == "from tar\n"
    assert (build / "path-text.txt").read_text(encoding="utf-8") == "path text\n"
    assert (build / "truncate.dat").read_bytes() == b"abc"
    assert not (build / "path-final.txt").exists()
    assert not (build / "path-empty").exists()
    assert not (build / "os-remove.txt").exists()
    assert not (build / "os-unlink.txt").exists()
    assert (build / "os-final.txt").read_text(encoding="utf-8") == "os motion"
    assert not (build / "os-empty").exists()
    assert not (build / "os-remove-parent").exists()
    for name in ("shutil-copy.txt", "shutil-copy2.txt", "shutil-copyfile.txt"):
        assert (build / name).read_text(encoding="utf-8") == "ALPHA beta\n"
    assert (build / "shutil-moved.txt").read_text(encoding="utf-8") == "copied source\n"
    assert not (build / "shutil-tree").exists()
    assert (snapshot_copy / "out/artifact/stage13-file-api.tar.gz").read_text(
        encoding="utf-8"
    ) == "file api artifact\n"


def test_stage13_every_normative_file_api_replays_through_two_verifies(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    uvx_export: Any,
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "file api project"
    shutil.copytree(fixture_root / "projects/stage13_file_api_matrix", project)
    shutil.copytree(fixture_root / "conan_config", tmp_path / "conan-config")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    export_data["project"] = {
        "recipe": "./file api project/conanfile.py",
        "source_root": "./file api project",
    }
    export_data["output"] = "./snapshot output"
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["artifacts"] = {"globs": ["*.tar.gz"]}
    export_data["debug"] = {"enabled": True}
    config_path = make_config_file(export_data)
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    environment = os.environ.copy()
    environment["TMPDIR"] = str(temporary)
    completed = uvx_export(config_path, tmp_path, environment=environment)
    output = tmp_path / "snapshot output"

    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    assert completed.stdout.strip() == str(output)
    staging_roots = list(temporary.glob("conansnap-staging-*"))
    assert len(staging_roots) == 1
    records = [
        json.loads(line)
        for line in (staging_roots[0] / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    captured_apis = [record["api"] for record in records if record.get("kind") == "file"]
    assert list(dict.fromkeys(captured_apis)) == list(EXPECTED_APIS)
    assert set(captured_apis) == set(EXPECTED_APIS)
    for api in EXPECTED_APIS:
        expected_count = captured_apis.count("conan.save") if api == "conan.save" else 1
        assert captured_apis.count(api) == expected_count
    script = (output / "build.sh").read_text(encoding="utf-8")
    script_tokens = shlex.split(script)
    rendered_apis = [
        script_tokens[index + 2]
        for index, token in enumerate(script_tokens)
        if token == "conansnap_run_file_operation"
    ]
    assert rendered_apis == captured_apis
    assert (output / "sources/main/patch-target.txt").read_text(encoding="utf-8") == "old\n"
    assert (output / "sources/main/conan-remove-tree/remove.txt").is_file()
    assert not (output / "work").exists()
    assert not (output / "out").exists()
    debug_base = tmp_path / "snapshot output.conansnap-debug"
    debug_roots = [path for path in debug_base.iterdir() if path.is_dir()]
    assert len(debug_roots) == 1
    for run_number in (1, 2):
        verification = (debug_roots[0] / "verify" / f"run-{run_number}.log").read_text(
            encoding="utf-8"
        )
        assert "return_code: 0" in verification

    snapshot_copy = tmp_path / "relocated snapshot"
    shutil.copytree(output, snapshot_copy)
    for run_number in (1, 2):
        caller = tmp_path / f"caller {run_number}"
        caller.mkdir()
        replayed = subprocess.run(
            ["/bin/bash", str(snapshot_copy / "build.sh")],
            cwd=caller,
            env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"},
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        assert replayed.returncode == 0, (replayed.stdout, replayed.stderr)
        assert_file_results(snapshot_copy, True)
        if run_number == 1:
            next((snapshot_copy / "work/main").rglob("renamed.txt")).write_text(
                "corrupted", encoding="utf-8"
            )
