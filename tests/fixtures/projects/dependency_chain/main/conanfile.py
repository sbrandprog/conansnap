import os

from conan import ConanFile
from conan.tools.cmake import CMakeDeps, CMakeToolchain, cmake_layout
from conan.tools.files import save


class DependencyChainMain(ConanFile):
    name = "dependencymain"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"
    requires = "liba/1.0"
    exports_sources = "*"

    def layout(self):
        cmake_layout(self)

    def generate(self):
        CMakeToolchain(self).generate()
        CMakeDeps(self).generate()

    def build(self):
        save(self, os.path.join(self.build_folder, "main-marker.txt"), "main\n")
        self.run(
            f'cmake -S "{self.source_folder}" -B "{self.build_folder}" -G Ninja '
            f'-DCMAKE_BUILD_TYPE=Release '
            f'-DCMAKE_PREFIX_PATH="{self.generators_folder}" '
            f'-DCMAKE_TOOLCHAIN_FILE="{self.generators_folder}/conan_toolchain.cmake"',
            env=None,
        )
        self.run(f'cmake --build "{self.build_folder}"', env=None)
        self.run(
            f'cmake --install "{self.build_folder}" '
            f'--prefix "{self.build_folder}/original prefix"',
            env=None,
        )
        self.run(f'cmake --build "{self.build_folder}" --target package', env=None)
