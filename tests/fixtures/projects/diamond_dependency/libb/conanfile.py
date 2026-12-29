import os

from conan import ConanFile
from conan.tools.files import save


class LibBRecipe(ConanFile):
    name = "libb"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"
    requires = "common/1.0"
    tool_requires = "tool/1.0"

    def package(self):
        save(self, os.path.join(self.package_folder, "include", "libb.txt"), "libb\n")

    def package_info(self):
        self.cpp_info.includedirs = ["include"]
