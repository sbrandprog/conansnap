from conan import ConanFile
from conan.tools.files import copy


class Stage13CleanupDependency(ConanFile):
    name = "stage13cleanupdep"
    version = "1.0"
    exports_sources = "*"

    def layout(self):
        self.folders.build = "build"
        self.folders.generators = "build/generators"

    def package(self):
        copy(self, "dep-identity.txt", self.source_folder, self.package_folder)

    def package_id(self):
        self.info.clear()
