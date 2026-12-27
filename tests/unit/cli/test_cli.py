from pathlib import Path

import pytest

from conansnap.cli import main, select_config_path


def test_help_does_not_require_config_or_change_filesystem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    assert main(["--help"]) == 0

    captured = capsys.readouterr()
    assert "usage: conansnap" in captured.out
    assert captured.err == ""
    assert list(tmp_path.iterdir()) == []


def test_version_uses_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0

    captured = capsys.readouterr()
    assert captured.out.startswith("conansnap ")
    assert captured.err == ""


@pytest.mark.parametrize("arguments", [["config.yaml"], ["--unknown"], ["--config"]])
def test_invalid_arguments_return_code_2(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(arguments) == 2
    assert capsys.readouterr().err


def test_missing_default_config_returns_code_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    assert main([]) == 2

    captured = capsys.readouterr()
    assert str(tmp_path / "conansnap.yaml") in captured.err
    assert captured.out == ""


def test_explicit_config_path_is_relative_to_cwd(tmp_path: Path) -> None:
    assert select_config_path("configs/export.yaml", tmp_path) == (
        tmp_path / "configs" / "export.yaml"
    )


def test_default_config_is_only_in_cwd(tmp_path: Path) -> None:
    assert select_config_path(None, tmp_path) == tmp_path / "conansnap.yaml"
