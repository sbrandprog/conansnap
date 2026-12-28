from conansnap.tracing.patches.conan_files import install_conan_files_patches
from conansnap.tracing.patches.conanfile import wrap_conanfile_run
from conansnap.tracing.patches.os_ops import install_os_patches
from conansnap.tracing.patches.pathlib_ops import install_pathlib_patches
from conansnap.tracing.patches.shutil_ops import install_shutil_patches


def install_preload() -> None:
    from conan.internal.model.conan_file import ConanFile

    if not getattr(ConanFile.run, "__conansnap_patch__", False):
        ConanFile.run = wrap_conanfile_run(ConanFile.run)
    install_conan_files_patches()
    install_pathlib_patches()
    install_os_patches()
    install_shutil_patches()
