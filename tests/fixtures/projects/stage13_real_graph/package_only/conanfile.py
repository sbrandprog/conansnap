from conan import ConanFile
from conan.tools.cmake import CMake, CMakeToolchain, cmake_layout


class Stage13PackageOnly(ConanFile):
    name = "stage13packageonly"
    version = "1.0"
    package_type = "static-library"
    settings = "os", "arch", "compiler", "build_type"
    exports_sources = "*"

    def layout(self):
        cmake_layout(self)

    def generate(self):
        CMakeToolchain(self).generate()

    def package(self):
        cmake = CMake(self)
        cmake.configure()
        cmake.build()
        self.run(
            f'cmake --install "{self.build_folder}" --prefix "{self.package_folder}"',
            env=None,
        )

    def package_info(self):
        self.cpp_info.libs = ["stage13_package_only"]
        self.cpp_info.set_property("cmake_file_name", "stage13_package_only")
        self.cpp_info.set_property(
            "cmake_target_name", "stage13_package_only::stage13_package_only"
        )
