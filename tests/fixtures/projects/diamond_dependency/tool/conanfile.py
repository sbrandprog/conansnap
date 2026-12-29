import os

from conan import ConanFile
from conan.tools.files import save


class ToolRecipe(ConanFile):
    name = "tool"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"

    def package(self):
        save(self, os.path.join(self.package_folder, "bin", "tool.txt"), "tool\n")
