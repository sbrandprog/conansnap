import os
import shlex

from conan import ConanFile
from conan.tools.cmake import CMake, CMakeDeps, CMakeToolchain, cmake_layout


class Stage13RealGraphMain(ConanFile):
    name = "stage13main"
    version = "1.0"
    settings = "os", "arch", "compiler", "build_type"
    requires = "stage13header/1.0", "stage13packageonly/1.0"
    tool_requires = "stage13codegen/1.0", "stage13customsh/1.0"
    exports_sources = "*"

    def layout(self):
        cmake_layout(self)

    def generate(self):
        CMakeToolchain(self).generate()
        CMakeDeps(self).generate()

    def build(self):
        codegen = os.path.join(
            self.dependencies.build["stage13codegen"].package_folder,
            "bin",
            "stage13_codegen",
        )
        external_shell = os.path.join(
            self.dependencies.build["stage13customsh"].package_folder,
            "bin",
            "sh",
        )
        generated_source = os.path.join(self.build_folder, "stage13_generated.c")
        generate_command = f'"{codegen}" "{generated_source}"'
        self.run(f'"{external_shell}" -c {shlex.quote(generate_command)}', env=None)
        cmake = CMake(self)
        cmake.configure()
        cmake.build()
        executable = os.path.join(self.build_folder, "stage13_real_graph")
        self.run(f'"{executable}"', env=None)
        self.run(
            f'cmake --install "{self.build_folder}" '
            f'--prefix "{self.build_folder}/original prefix"',
            env=None,
        )
        self.run(f'cmake --build "{self.build_folder}" --target package', env=None)
