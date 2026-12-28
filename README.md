# conansnap

`conansnap` exports a Conan 2 project and its dependencies into a self-contained source snapshot with an autonomous Bash build runner.

The exporter performs one fully traced `conan build`, generates a source-only snapshot, and verifies a relocated copy with two consecutive builds. A snapshot is reported as ready only after both verification builds succeed.

## Supported environment

- Linux; Windows and macOS are not supported in the current version.
- Python 3.12 or newer and `uv` for the exporter.
- Conan `>=2.33.0,<3.0.0`, installed from the distribution dependencies.
- Bash `>=4.4`, a compiler toolchain, and compatible CMake and Ninja/Make installations for snapshot builds.

Snapshot runners do not require Python, Conan, a Conan cache, network access, or the original export configuration. Project-specific tools and system dependencies must still be provided as declared external prerequisites.

## Usage

Run from a source checkout:

```bash
uvx --from . conansnap --config /path/to/conansnap.yaml
```

When the current directory is outside the checkout, pass its absolute path:

```bash
uvx --from /absolute/path/to/conansnap-source conansnap --config conansnap.yaml
```

After publication to a package index:

```bash
uvx conansnap --config /path/to/conansnap.yaml
```

A relative `--config` is resolved from the process working directory. Paths inside YAML are resolved from the YAML directory. Without `--config`, only `conansnap.yaml` in the current working directory is used.

The complete configuration schema and behavioral contract are in `spec/domains/CONFIG.md` and the other specification domains. The implementation plan is in [PLAN.md](PLAN.md).

## Development

Python 3.12 or newer and `uv` are required.

```bash
uv sync
uv run pytest
uv run ruff check .
uv run mypy
```

The distribution gate builds a fresh wheel, checks packaged hooks/preload/Bash resources, exercises non-editable and `uvx` entry points, and builds real snapshots without Python or Conan in the runner `PATH`.
