import os

from conan import ConanFile
from conan.tools.files import copy


class Stage13Header(ConanFile):
    name = "stage13header"
    version = "1.0"
    package_type = "header-library"
    settings = "os", "arch", "compiler", "build_type"
    exports_sources = "*"

    def package_id(self):
        self.info.clear()

    def package(self):
        copy(
            self,
            "*.h",
            os.path.join(self.source_folder, "include"),
            os.path.join(self.package_folder, "include"),
        )

    def package_info(self):
        self.cpp_info.bindirs = []
        self.cpp_info.libdirs = []
        self.cpp_info.set_property("cmake_file_name", "stage13_header")
        self.cpp_info.set_property("cmake_target_name", "stage13_header::stage13_header")
