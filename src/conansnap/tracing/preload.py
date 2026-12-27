from conansnap.tracing.patches.conanfile import wrap_conanfile_run


def install_preload() -> None:
    from conan.internal.model.conan_file import ConanFile

    if getattr(ConanFile.run, "__conansnap_patch__", False):
        return
    ConanFile.run = wrap_conanfile_run(ConanFile.run)
