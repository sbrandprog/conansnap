import os

from conan import ConanFile
from conan.tools.files import save


class DiamondMainRecipe(ConanFile):
    name = "diamondmain"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"
    requires = "liba/1.0", "libb/1.0"

    def build(self):
        save(self, os.path.join(self.build_folder, "main-marker.txt"), "main\n")
