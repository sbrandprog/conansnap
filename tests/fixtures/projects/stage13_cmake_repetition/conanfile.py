import os

from conan import ConanFile
from conan.tools.cmake import CMakeToolchain, cmake_layout
from conan.tools.files import save


class Stage13CmakeRepetition(ConanFile):
    name = "stage13cmakerepetition"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"

    def layout(self):
        cmake_layout(self)

    def generate(self):
        CMakeToolchain(self).generate()
        save(
            self,
            os.path.join(self.build_folder, "bootstrap", "configure-input.cmake"),
            'set(STAGE13_GENERATED_VALUE "captured-before-configure")\n',
        )

    def configure_variant(self, folder, variant):
        self.run(
            f'cmake -S "{self.source_folder}" -B "{folder}" -G Ninja '
            f"-DCMAKE_BUILD_TYPE=Release "
            f'-DCMAKE_TOOLCHAIN_FILE="{self.generators_folder}/conan_toolchain.cmake" '
            f"-DSTAGE13_VARIANT={variant} "
            f"-DSTAGE13_CONFIGURE_INPUT:FILEPATH="
            f'"{self.build_folder}/bootstrap/configure-input.cmake" '
            f'-DCMAKE_INSTALL_PREFIX="{self.build_folder}/original-{variant}-prefix"',
            env=None,
        )

    def build(self):
        alpha = os.path.join(self.build_folder, "alpha")
        beta = os.path.join(self.build_folder, "beta")
        self.configure_variant(alpha, "alpha")
        self.run(
            f'cmake --build "{alpha}" --target stage13_alpha_app stage13_alpha_helper',
            env=None,
        )
        self.run(
            f'cmake --install "{alpha}" --prefix "{self.build_folder}/alpha-install-override"',
            env=None,
        )
        self.run(f'cmake --build "{alpha}" --target package', env=None)
        self.run(
            f'cpack --config "{alpha}/CPackConfig.cmake" -G ZIP -B "{alpha}/cpack-zip"',
            env=None,
        )
        self.configure_variant(beta, "beta")
        self.run(f'cmake --build "{beta}" --target stage13_beta_app', env=None)
        self.run(f'cmake --build "{beta}" --target install', env=None)
        self.run(f'cmake --build "{beta}" --target package', env=None)
        self.run(
            f'cpack --config "{beta}/CPackConfig.cmake" -G ZIP -B "{beta}/cpack-zip"',
            env=None,
        )
