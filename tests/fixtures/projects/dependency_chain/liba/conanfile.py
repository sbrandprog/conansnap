from conan import ConanFile
from conan.tools.cmake import CMake, CMakeDeps, CMakeToolchain, cmake_layout


class LibARecipe(ConanFile):
    name = "liba"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"
    requires = "libb/1.0"
    exports_sources = "*"

    def layout(self):
        cmake_layout(self)

    def generate(self):
        CMakeToolchain(self).generate()
        CMakeDeps(self).generate()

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
        self.cpp_info.libs = ["liba"]
