import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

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

    def _execute(self, command: list[str], arguments: list[str], home: Path) -> ConanCommandResult:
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
            raise ExportError(f"Failed to execute {shlex.join(command)}: {exc}") from exc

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

    def run(self, arguments: list[str], home: Path) -> ConanCommandResult:
        return self._execute([self._executable(), *arguments], arguments, home)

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
        return self._execute(command, arguments, home)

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
        return self._execute(command, arguments, home)
