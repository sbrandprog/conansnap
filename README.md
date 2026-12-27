# conansnap

`conansnap` exports a Conan 2 project and its dependencies into a self-contained source snapshot with an autonomous Bash build runner.

The implementation is at an early stage. The current scope includes the package skeleton, CLI, strict YAML configuration, and export path planning.

## Development

Python 3.12 or newer and `uv` are required.

```bash
uv sync
uv run pytest
uv run ruff check .
uv run mypy
```

Run the CLI from the source tree:

```bash
uvx --from . conansnap --help
uvx --from . conansnap --config /path/to/conansnap.yaml
```

The implementation plan is documented in [PLAN.md](PLAN.md).
