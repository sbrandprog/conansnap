import re
from pathlib import PurePosixPath

_LICENSE_NAME = re.compile(
    r"^(?:LICENSE|LICENCE|COPYING|NOTICE|COPYRIGHT)(?:[._-].*)?$",
    re.IGNORECASE,
)


def is_license_name(name: str) -> bool:
    return _LICENSE_NAME.match(name) is not None


class BuiltinCleaner:
    def __init__(self, name: str) -> None:
        self.name = name

    def matches(self, relative_path: PurePosixPath, is_dir: bool) -> bool:
        raise NotImplementedError


class CiCleaner(BuiltinCleaner):
    def matches(self, relative_path: PurePosixPath, is_dir: bool) -> bool:
        return not is_dir and relative_path.name == ".gitlab-ci.yml"


class ConanCleaner(BuiltinCleaner):
    def matches(self, relative_path: PurePosixPath, is_dir: bool) -> bool:
        return not is_dir and relative_path.name in {"conanfile.py", "conandata.yml"}


class DocsCleaner(BuiltinCleaner):
    def matches(self, relative_path: PurePosixPath, is_dir: bool) -> bool:
        if is_dir:
            return False
        name = relative_path.name
        return name.endswith(".md") and not is_license_name(name)


class JustCleaner(BuiltinCleaner):
    def matches(self, relative_path: PurePosixPath, is_dir: bool) -> bool:
        return not is_dir and relative_path.name in {"justfile", "Justfile"}


class LicenseCleaner(BuiltinCleaner):
    def matches(self, relative_path: PurePosixPath, is_dir: bool) -> bool:
        return not is_dir and is_license_name(relative_path.name)


class VcsCleaner(BuiltinCleaner):
    def matches(self, relative_path: PurePosixPath, is_dir: bool) -> bool:
        return is_dir and relative_path.name == ".git"


BUILTIN_CLEANERS: dict[str, BuiltinCleaner] = {
    cleaner.name: cleaner
    for cleaner in (
        CiCleaner("ci"),
        ConanCleaner("conan"),
        DocsCleaner("docs"),
        JustCleaner("just"),
        LicenseCleaner("license"),
        VcsCleaner("vcs"),
    )
}

BUILTIN_NAMES = tuple(sorted(BUILTIN_CLEANERS))
