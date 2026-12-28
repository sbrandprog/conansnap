import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.e2e

EXPECTED_LABELS = [
    "configure-alpha",
    "build-alpha-targets",
    "install-alpha-prefix",
    "package-alpha-target",
    "cpack-alpha-direct",
    "configure-beta",
    "build-beta-target",
    "install-beta-target",
    "package-beta-target",
    "cpack-beta-direct",
]
EXPECTED_ARTIFACTS = {
    "stage13-alpha.tar.gz",
    "stage13-alpha.zip",
    "stage13-beta.tar.gz",
    "stage13-beta.zip",
}


def command_label(command: str) -> str:
    variant = "alpha" if "alpha" in command else "beta"
    if command.startswith("cpack "):
        return f"cpack-{variant}-direct"
    if command.startswith("cmake -S "):
        return f"configure-{variant}"
    if " --install " in command:
        return f"install-{variant}-prefix"
    if "--target package" in command:
        return f"package-{variant}-target"
    if "--target install" in command:
        return f"install-{variant}-target"
    if "--target stage13_alpha_app stage13_alpha_helper" in command:
        return "build-alpha-targets"
    if "--target stage13_beta_app" in command:
        return "build-beta-target"
    raise AssertionError(command)


def assert_replay_results(snapshot_copy: Path) -> None:
    generated = next((snapshot_copy / "work/main").rglob("bootstrap/configure-input.cmake"))
    build_root = generated.parent.parent
    assert generated.read_text(encoding="utf-8") == (
        'set(STAGE13_GENERATED_VALUE "captured-before-configure")\n'
    )
    for variant in ("alpha", "beta"):
        cache = build_root / f"{variant}/CMakeCache.txt"
        assert f"STAGE13_CONFIGURE_INPUT:FILEPATH={generated}" in cache.read_text(
            encoding="utf-8"
        )
    for name in ("stage13_alpha_app", "stage13_alpha_helper", "stage13_beta_app"):
        assert (snapshot_copy / f"out/install/bin/{name}").is_file()
    artifacts = {path.name for path in (snapshot_copy / "out/artifact").iterdir() if path.is_file()}
    assert artifacts == EXPECTED_ARTIFACTS


def test_stage13_repeated_cmake_calls_and_preconfigure_generated_capture(
    export_data: dict[str, Any],
    make_config_file: Any,
    tmp_path: Path,
    uvx_export: Any,
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    project = tmp_path / "cmake repetition project"
    shutil.copytree(fixture_root / "projects/stage13_cmake_repetition", project)
    shutil.copytree(fixture_root / "conan_config", tmp_path / "conan-config")
    (tmp_path / "conan.lock").write_text('{"version": "0.5"}\n', encoding="utf-8")
    export_data["project"] = {
        "recipe": "./cmake repetition project/conanfile.py",
        "source_root": "./cmake repetition project",
    }
    export_data["output"] = "./snapshot output"
    export_data["conan_home"] = {
        "path": "./isolated-home",
        "config_install": [{"source": "./conan-config", "type": "dir"}],
    }
    export_data["artifacts"] = {
        "globs": [
            "alpha/stage13-alpha.tar.gz",
            "alpha/cpack-zip/stage13-alpha.zip",
            "beta/stage13-beta.tar.gz",
            "beta/cpack-zip/stage13-beta.zip",
        ]
    }
    export_data["generated_capture"] = [
        {
            "glob": "bootstrap/configure-input.cmake",
            "required": True,
        }
    ]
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
    original_commands = [
        json.loads(line)
        for line in (staging_roots[0] / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    assert [command_label(record["command"]) for record in original_commands] == EXPECTED_LABELS
    assert all("@@SNAPSHOT_ROOT" not in record["command"] for record in original_commands)
    script = (output / "build.sh").read_text(encoding="utf-8")
    script_tokens = shlex.split(script)
    replay_commands = [
        {
            "operation_id": script_tokens[index + 1],
            "cpack": script_tokens[index + 5] == "1",
            "command": script_tokens[index + 8],
        }
        for index, token in enumerate(script_tokens)
        if token == "conansnap_run_command"
    ]
    assert [command_label(item["command"]) for item in replay_commands] == EXPECTED_LABELS
    assert [item["operation_id"] for item in replay_commands] == [
        record["operation_id"] for record in original_commands
    ]
    for label, operation in zip(EXPECTED_LABELS, replay_commands, strict=True):
        assert operation["cpack"] is (label.startswith("package-") or label.startswith("cpack-"))
        if label.startswith("configure-"):
            assert operation["command"].endswith(
                ' -DCMAKE_INSTALL_PREFIX="@@SNAPSHOT_ROOT:out-install@@"'
            )
    alpha_install = replay_commands[2]["command"]
    assert '--prefix "@@SNAPSHOT_ROOT:out-install@@"' in alpha_install
    assert "alpha-install-override" not in alpha_install
    beta_install = replay_commands[7]["command"]
    assert "--target install" in beta_install
    assert "--prefix" not in beta_install
    generated_template = output / "generated/main/bootstrap/configure-input.cmake"
    assert generated_template.read_text(encoding="utf-8") == (
        'set(STAGE13_GENERATED_VALUE "captured-before-configure")\n'
    )
    assert not (output / "sources/main/bootstrap").exists()
    assert script.index("conansnap_prepare_node ") < script.index("conansnap_run_command ")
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
            timeout=180,
        )
        assert replayed.returncode == 0, (replayed.stdout, replayed.stderr)
        assert_replay_results(snapshot_copy)
        if run_number == 1:
            generated = next(
                (snapshot_copy / "work/main").rglob("bootstrap/configure-input.cmake")
            )
            generated.write_text(
                'set(STAGE13_GENERATED_VALUE "corrupted-between-runs")\n',
                encoding="utf-8",
            )
            (snapshot_copy / "out/artifact/stale.zip").write_text("stale", encoding="utf-8")
