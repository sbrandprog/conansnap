import os

from conan import ConanFile
from conan.tools.files import save


class Stage13CleanupMain(ConanFile):
    name = "stage13cleanupmain"
    version = "0.1"
    requires = "stage13cleanupdep/1.0"

    def layout(self):
        self.folders.build = "build"
        self.folders.generators = "build/generators"

    def build(self):
        save(
            self,
            os.path.join(self.build_folder, "stage13-cleanup.tar.gz"),
            "cleanup artifact\n",
        )
