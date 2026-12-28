import os
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from conansnap.diagnostics.actions import get_action_log, log_event
from conansnap.errors import ExportError


@dataclass(frozen=True)
class ConanCommandResult:
    arguments: tuple[str, ...]
    return_code: int
    stdout: str
    stderr: str


class ConanCommandRunner:
    def __init__(self, executable: Path | None = None) -> None:
        self.executable = executable

    def _executable(self) -> str:
        if self.executable is not None:
            return str(self.executable)
        executable_directory = Path(sys.executable).parent
        search_path = os.pathsep.join([str(executable_directory), os.environ.get("PATH", "")])
        executable = shutil.which("conan", path=search_path)
        if executable is None:
            raise ExportError("Conan executable was not found in the exporter environment")
        return executable

    def _execute(
        self,
        command: list[str],
        arguments: list[str],
        home: Path,
        *,
        label: str | None = None,
    ) -> ConanCommandResult:
        descriptor = label or "conan-command"
        rendered = shlex.join(command)
        started = time.perf_counter()
        log_event(
            "COMMAND",
            f"Starting {descriptor}: {rendered}\n"
            f"cwd={os.getcwd()}\nCONAN_HOME={home}",
        )
        environment = os.environ.copy()
        environment["CONAN_HOME"] = str(home)
        try:
            completed = subprocess.run(
                command,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            log_event("COMMAND", f"Failed to start {descriptor}: {exc}")
            raise ExportError(f"Failed to execute {shlex.join(command)}: {exc}") from exc

        duration = time.perf_counter() - started
        output_paths = get_action_log().write_command_output(
            descriptor,
            completed.stdout,
            completed.stderr,
        )
        references = ""
        if output_paths is not None:
            references = (
                f"\nstdout={output_paths[0]}\nstderr={output_paths[1]}"
            )
        log_event(
            "COMMAND",
            f"Finished {descriptor}: code={completed.returncode} "
            f"duration={duration:.3f}s{references}",
        )
        result = ConanCommandResult(
            arguments=tuple(arguments),
            return_code=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
        if completed.returncode != 0:
            details = completed.stderr.strip() or completed.stdout.strip()
            message = (
                f"Conan command failed with code {completed.returncode}: {shlex.join(command)}"
            )
            if details:
                message = f"{message}\n{details}"
            raise ExportError(message)
        return result

    def _run_label(self, arguments: list[str]) -> str:
        if arguments[:2] == ["graph", "info"]:
            return "conan-graph-info"
        if arguments[:2] == ["graph", "build-order"]:
            return "conan-graph-build-order"
        if arguments[:2] == ["config", "install"]:
            return "conan-config-install"
        return "conan-command"

    def run(self, arguments: list[str], home: Path) -> ConanCommandResult:
        return self._execute(
            [self._executable(), *arguments],
            arguments,
            home,
            label=self._run_label(arguments),
        )

    def run_traced(self, arguments: list[str], home: Path, trace_path: Path) -> ConanCommandResult:
        command = [
            sys.executable,
            "-m",
            "conansnap.conan.wrapper",
            "--trace",
            str(trace_path),
            "--",
            *arguments,
        ]
        return self._execute(command, arguments, home, label="conan-trace")

    def run_capture(
        self,
        arguments: list[str],
        home: Path,
        staging_root: Path,
        main_source_root: Path,
    ) -> ConanCommandResult:
        command = [
            sys.executable,
            "-m",
            "conansnap.conan.wrapper",
            "--staging",
            str(staging_root),
            "--main-source-root",
            str(main_source_root),
            "--",
            *arguments,
        ]
        return self._execute(command, arguments, home, label="conan-build")
