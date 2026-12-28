import os
import shutil
from pathlib import Path

from conan import ConanFile
from conan.tools.cmake import CMakeToolchain
from conan.tools.files import copy, mkdir, replace_in_file, save


class FileOperationsRecipe(ConanFile):
    name = "fileoperations"
    version = "0.1"
    settings = "os", "arch", "compiler", "build_type"

    def generate(self):
        CMakeToolchain(self).generate()

    def build(self):
        build_folder = self.build_folder
        source_folder = self.source_folder
        nested = os.path.join(build_folder, "nested", "dir")
        os.makedirs(nested, exist_ok=True)
        generated = Path(os.path.join(build_folder, "generated.txt"))
        generated.write_text(f"root={build_folder}\n", encoding="utf-8")
        shutil.copy2(generated, os.path.join(nested, "copy.txt"))
        saved = os.path.join(build_folder, "saved.txt")
        save(self, saved, "alpha beta\n")
        replace_in_file(self, saved, "alpha", "ALPHA")
        copy(self, "*.txt", source_folder, os.path.join(build_folder, "copied"))
        mkdir(self, os.path.join(build_folder, "made"))
        self.run(
            f'cmake -S "{source_folder}" -B "{build_folder}" -G Ninja '
            f'-DCMAKE_BUILD_TYPE=Release '
            f'-DCMAKE_TOOLCHAIN_FILE="{self.generators_folder}/conan_toolchain.cmake"',
            env=None,
        )
        self.run(f'cmake --build "{build_folder}"', env=None)
        self.run(f'cmake --build "{build_folder}" --target package', env=None)
