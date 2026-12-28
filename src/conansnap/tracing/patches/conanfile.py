import inspect
import os
import re
import subprocess
from collections.abc import Callable
from functools import wraps
from typing import Any, cast

from conansnap.errors import ExportError
from conansnap.model.trace import CommandOperation
from conansnap.tracing.patches.common import log_interception_error
from conansnap.tracing.state import TraceState


def _environment(
    conanfile: Any,
    env: Any,
    scope: str,
    cwd: str | None,
) -> dict[str, str]:
    selected_env = env
    if selected_env == "":
        selected_env = "conanbuild" if scope == "build" else "conanrun"
    envfiles = (
        [selected_env] if selected_env and isinstance(selected_env, str) else (selected_env or [])
    )
    if not envfiles:
        return dict(os.environ)

    from conan.tools.env.environment import environment_wrap_command

    envfiles_folder = conanfile.generators_folder or os.getcwd()
    probe = environment_wrap_command(
        conanfile,
        envfiles,
        envfiles_folder,
        "/usr/bin/env -0",
        accepted_extensions=("sh",),
    )
    completed = subprocess.run(
        probe,
        shell=True,
        cwd=cwd,
        env=os.environ.copy(),
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        details = completed.stderr.decode("utf-8", errors="replace").strip()
        raise ExportError(f"Failed to capture effective command environment: {details}")

    environment: dict[str, str] = {}
    for item in completed.stdout.split(b"\0"):
        if not item:
            continue
        name, separator, value = item.partition(b"=")
        if separator:
            environment[os.fsdecode(name)] = os.fsdecode(value)
    return environment


_ENV_ASSIGNMENT = re.compile(
    r"(?:^|[;&|\s])(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)="
)
_ENV_UNSET = re.compile(r"(?:^|[;&|\s])unset\s+([A-Za-z_][A-Za-z0-9_]*)")
_ENV_SOURCE = re.compile(
    r"""(?:^|[;&|\s])(?:\.|source)\s+(?:"([^"]+)"|'([^']+)'|([^\s;]+))"""
)


def _explicit_environment(
    conanfile: Any,
    env: Any,
    scope: str,
) -> tuple[str, ...]:
    names: set[str] = set()
    if isinstance(env, dict):
        names.update(str(key) for key in env)
        return tuple(sorted(names))
    selected_env = env
    if selected_env == "":
        selected_env = "conanbuild" if scope == "build" else "conanrun"
    envfiles = (
        [selected_env] if selected_env and isinstance(selected_env, str) else (selected_env or [])
    )
    if not envfiles:
        return ()

    def parse_file(candidate: str, visited: set[str]) -> None:
        if candidate in visited or not os.path.isfile(candidate):
            return
        visited.add(candidate)
        try:
            with open(candidate, encoding="utf-8", errors="replace") as stream:
                content = stream.read()
        except OSError:
            return
        for match in _ENV_ASSIGNMENT.finditer(content):
            names.add(match.group(1))
        for match in _ENV_UNSET.finditer(content):
            names.add(match.group(1))
        directory = os.path.dirname(candidate)
        for match in _ENV_SOURCE.finditer(content):
            referenced = match.group(1) or match.group(2) or match.group(3)
            if not referenced:
                continue
            if not os.path.isabs(referenced):
                referenced = os.path.join(directory, referenced)
            parse_file(referenced, visited)
            if not referenced.endswith((".sh", ".bat", ".ps1")):
                parse_file(f"{referenced}.sh", visited)

    envfiles_folder = conanfile.generators_folder or os.getcwd()
    visited: set[str] = set()
    for entry in envfiles:
        if not isinstance(entry, str):
            continue
        candidates: list[str] = []
        if os.path.isabs(entry):
            candidates.append(entry)
            if not entry.endswith((".sh", ".bat", ".ps1")):
                candidates.append(f"{entry}.sh")
        else:
            candidates.append(os.path.join(envfiles_folder, entry))
            if not entry.endswith((".sh", ".bat", ".ps1")):
                candidates.append(os.path.join(envfiles_folder, f"{entry}.sh"))
        for candidate in candidates:
            parse_file(candidate, visited)
    return tuple(sorted(names))


def _record(
    state: TraceState,
    bound: inspect.BoundArguments,
    environment: dict[str, str],
    explicit_environment: tuple[str, ...],
    return_code: int,
) -> None:
    if state.node is None or state.phase is None:
        raise ExportError("Cannot record a command without active node and phase")
    sequence, operation_id = state.recorder.next_operation_id()
    cwd = bound.arguments.get("cwd")
    effective_cwd = os.path.abspath(cwd or os.getcwd())
    with state.suspended():
        operation = CommandOperation(
            operation_id=operation_id,
            sequence=sequence,
            node=state.node,
            phase=state.phase,
            command=bound.arguments["command"],
            cwd=effective_cwd,
            environment=environment,
            shell=bound.arguments.get("shell", True),
            scope=bound.arguments.get("scope", "build"),
            ignore_errors=bound.arguments.get("ignore_errors", False),
            quiet=bound.arguments.get("quiet", False),
            return_code=return_code,
            explicit_environment=explicit_environment,
        )
        state.recorder.record(operation)


def wrap_conanfile_run(original: Callable[..., Any]) -> Callable[..., Any]:
    signature = inspect.signature(original)

    @wraps(original)
    def wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
        from conansnap.tracing.state import get_tracing_state

        state = get_tracing_state()
        if state is None or not state.begin_operation():
            return original(self, *args, **kwargs)
        try:
            try:
                bound = signature.bind(self, *args, **kwargs)
                bound.apply_defaults()
            except BaseException as exc:
                log_interception_error(state, "conanfile.run", exc)
                raise
            try:
                with state.suspended():
                    environment = _environment(
                        self,
                        bound.arguments.get("env"),
                        bound.arguments.get("scope", "build"),
                        bound.arguments.get("cwd"),
                    )
                    explicit_names = _explicit_environment(
                        self,
                        bound.arguments.get("env"),
                        bound.arguments.get("scope", "build"),
                    )
            except BaseException as exc:
                log_interception_error(state, "conanfile.run", exc)
                raise
            from conan.internal.util import runners

            original_conan_run = runners.conan_run
            return_codes: list[int] = []

            def capturing_conan_run(*run_args: Any, **run_kwargs: Any) -> int:
                return_code = int(original_conan_run(*run_args, **run_kwargs))
                return_codes.append(return_code)
                return return_code

            runners.conan_run = capturing_conan_run
            try:
                result = original(self, *args, **kwargs)
            except BaseException:
                if return_codes:
                    try:
                        _record(
                            state,
                            bound,
                            environment,
                            explicit_names,
                            return_codes[-1],
                        )
                    except BaseException as record_exc:
                        log_interception_error(state, "conanfile.run", record_exc)
                        raise
                raise
            finally:
                runners.conan_run = original_conan_run

            return_code = result if isinstance(result, int) else return_codes[-1]
            try:
                _record(state, bound, environment, explicit_names, return_code)
            except BaseException as exc:
                log_interception_error(state, "conanfile.run", exc)
                raise
            return result
        finally:
            state.end_operation()

    cast(Any, wrapped).__conansnap_patch__ = True
    cast(Any, wrapped).__conansnap_original__ = original
    return wrapped
