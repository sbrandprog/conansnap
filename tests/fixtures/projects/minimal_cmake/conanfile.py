from conan import ConanFile
from conan.tools.cmake import CMakeToolchain


class MinimalCmakeRecipe(ConanFile):
    name = "minimalcmake"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"

    def generate(self):
        CMakeToolchain(self).generate()

    def build(self):
        self.run(
            f'cmake -S "{self.source_folder}" -B "{self.build_folder}" -G Ninja '
            f'-DCMAKE_BUILD_TYPE=Release '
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
