import os

from conan import ConanFile
from conan.tools.cmake import CMake, CMakeToolchain, cmake_layout


class Stage13CodeGenerator(ConanFile):
    name = "stage13codegen"
    version = "1.0"
    package_type = "application"
    settings = "os", "arch", "compiler", "build_type"
    exports_sources = "*"

    def layout(self):
        cmake_layout(self)

    def generate(self):
        CMakeToolchain(self).generate()

    def build(self):
        cmake = CMake(self)
        cmake.configure()
        cmake.build()

    def package(self):
        self.run(
            f'cmake --install "{self.build_folder}" --prefix "{self.package_folder}"',
            env=None,
        )

    def package_info(self):
        self.buildenv_info.prepend_path(
            "PATH", os.path.join(self.package_folder, "bin")
        )
