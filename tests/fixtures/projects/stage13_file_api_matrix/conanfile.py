import os
import shutil
from pathlib import Path

from conan import ConanFile
from conan.tools.cmake import cmake_layout
from conan.tools.files import (
    copy,
    mkdir,
    patch,
    rename,
    replace_in_file,
    replace_prefix_in_pc_file,
    rm,
    rmdir,
    save,
    unzip,
)
from conan.tools.files.files import untargz


class Stage13FileApiMatrix(ConanFile):
    name = "stage13fileapimatrix"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"

    def layout(self):
        cmake_layout(self)

    def build(self):
        source = self.source_folder
        build = self.build_folder
        copied = os.path.join(build, "conan-copied")
        copy(
            self,
            ["*.txt", "*.tmp"],
            os.path.join(source, "copy-input"),
            copied,
            excludes=["copy-skip.tmp"],
        )
        saved = os.path.join(build, "saved.txt")
        renamed = os.path.join(build, "renamed.txt")
        save(self, saved, "alpha beta\n")
        rename(self, saved, renamed)
        replace_in_file(self, renamed, "alpha", "ALPHA")
        patch(
            self,
            patch_string=(
                "--- a/patch-target.txt\n+++ b/patch-target.txt\n@@ -1 +1 @@\n-old\n+patched\n"
            ),
            strip=1,
            fuzz=False,
        )
        pc_file = os.path.join(build, "package.pc")
        save(self, pc_file, "prefix=/original/prefix\nlibdir=${prefix}/lib\n")
        replace_prefix_in_pc_file(self, pc_file, os.path.join(build, "pc prefix"))
        rm_folder = os.path.join(build, "conan-rm")
        mkdir(self, rm_folder)
        save(self, os.path.join(rm_folder, "drop.tmp"), "drop")
        save(self, os.path.join(rm_folder, "keep.tmp"), "keep")
        save(self, os.path.join(rm_folder, "keep.txt"), "keep")
        rm(self, "*.tmp", rm_folder, recursive=True, excludes=["keep.tmp"])
        rmdir(self, os.path.join(source, "conan-remove-tree"))
        unzip(
            self,
            os.path.join(source, "archives", "input.zip"),
            os.path.join(build, "unzipped"),
            strip_root=True,
        )
        untargz(
            os.path.join(source, "archives", "input.tar.gz"),
            os.path.join(build, "untarred"),
            strip_root=True,
        )

        path_text = Path(build, "path-text.txt")
        path_text.write_text("path text\n", encoding="utf-8")
        truncate_file = Path(build, "truncate.dat")
        truncate_file.write_bytes(b"abcdef")
        path_motion = Path(build, "path-motion.txt")
        path_motion.touch(mode=0o600)
        path_empty = Path(build, "path-empty")
        path_empty.mkdir()
        path_mid = Path(build, "path-mid.txt")
        path_motion.rename(path_mid)
        path_final = Path(build, "path-final.txt")
        path_mid.replace(path_final)
        path_final.unlink()
        path_empty.rmdir()

        os_remove = os.path.join(build, "os-remove.txt")
        save(self, os_remove, "remove")
        os.remove(os_remove)
        os_unlink = os.path.join(build, "os-unlink.txt")
        save(self, os_unlink, "unlink")
        os.unlink(os_unlink)
        os_motion = os.path.join(build, "os-motion.txt")
        save(self, os_motion, "os motion")
        os_mid = os.path.join(build, "os-mid.txt")
        os_final = os.path.join(build, "os-final.txt")
        os.rename(os_motion, os_mid)
        os.replace(os_mid, os_final)
        os_empty = os.path.join(build, "os-empty")
        os.mkdir(os_empty, mode=0o700)
        os_removedirs = os.path.join(build, "os-remove-parent", "child")
        os.makedirs(os_removedirs)
        os.rmdir(os_empty)
        os.removedirs(os_removedirs)
        os.chmod(renamed, 0o640)
        os.chown(renamed, os.getuid(), os.getgid())
        os.truncate(truncate_file, 3)
        os.utime(renamed, ns=(1_700_000_000_123_456_789, 1_700_000_001_123_456_789))

        copy_file = os.path.join(build, "shutil-copy.txt")
        copy2_file = os.path.join(build, "shutil-copy2.txt")
        copyfile_file = os.path.join(build, "shutil-copyfile.txt")
        shutil.copy(renamed, copy_file)
        shutil.copy2(renamed, copy2_file)
        shutil.copyfile(renamed, copyfile_file)
        tree = os.path.join(build, "shutil-tree")
        shutil.copytree(copied, tree, copy_function=shutil.copy2)
        shutil.copymode(renamed, copyfile_file)
        shutil.copystat(renamed, copyfile_file)
        moved = os.path.join(build, "shutil-moved.txt")
        shutil.move(os.path.join(tree, "copy-source.txt"), moved)
        shutil.rmtree(tree)
        shutil.chown(renamed, user=os.getuid(), group=os.getgid())
        save(self, os.path.join(build, "stage13-file-api.tar.gz"), "file api artifact\n")
