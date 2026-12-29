import os

from conan import ConanFile
from conan.tools.files import save


class CommonRecipe(ConanFile):
    name = "common"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"

    def package(self):
        save(self, os.path.join(self.package_folder, "include", "common.txt"), "common\n")

    def package_info(self):
        self.cpp_info.includedirs = ["include"]
