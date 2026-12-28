from pathlib import Path

import pytest

from conansnap.errors import ExportError
from conansnap.platforms.unix import UnixPlatform
from conansnap.verify.environment import verification_environment


def test_verification_environment_uses_system_baseline_and_empty_conan_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HOME", "/test/home")
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setenv("SECRET_VALUE", "secret")
    monkeypatch.setenv("PATH", "/custom/bin:/other/bin")
    monkeypatch.setenv("CONAN_HOME", "/original/conan-home")
    conan_home = tmp_path / "verify conan home"

    environment = verification_environment(UnixPlatform(), conan_home)

    assert environment["HOME"] == "/test/home"
    assert environment["LANG"] == "C.UTF-8"
    assert environment["PATH"] == "/usr/local/bin:/usr/bin:/bin"
    assert environment["CONAN_HOME"] == str(conan_home)
    assert "SECRET_VALUE" not in environment
    assert "/custom/bin" not in environment["PATH"]
    assert "/original/conan-home" not in environment.values()


def test_verification_environment_rejects_conan_in_constructed_path(tmp_path: Path) -> None:
    clean_bin = tmp_path / "clean-bin"
    fake_bin = tmp_path / "fake-system-bin"
    clean_bin.mkdir()
    fake_bin.mkdir()
    fake_conan = fake_bin / "conan"
    fake_conan.write_text("", encoding="utf-8")
    fake_conan.chmod(0o755)

    class FakeConanPlatform(UnixPlatform):
        def system_path(self) -> tuple[Path, ...]:
            return (clean_bin, fake_bin)

    with pytest.raises(ExportError) as error:
        verification_environment(FakeConanPlatform(), tmp_path / "conan-home")

    assert "Verification PATH must not contain a conan executable" in str(error.value)
    assert str(fake_conan) in str(error.value)


def test_verification_environment_ignores_non_executable_conan_file(tmp_path: Path) -> None:
    system_bin = tmp_path / "system-bin"
    system_bin.mkdir()
    (system_bin / "conan").write_text("", encoding="utf-8")

    class NonExecutableConanPlatform(UnixPlatform):
        def system_path(self) -> tuple[Path, ...]:
            return (system_bin,)

    environment = verification_environment(NonExecutableConanPlatform(), tmp_path / "conan-home")

    assert environment["PATH"] == str(system_bin)
