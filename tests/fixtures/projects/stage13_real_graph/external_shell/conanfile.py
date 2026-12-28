import os

from conan import ConanFile
from conan.tools.files import save


class Stage13CustomShell(ConanFile):
    name = "stage13customsh"
    version = "1.0"
    package_type = "application"
    settings = "os", "arch", "compiler", "build_type"
    exports_sources = "*"

    def package(self):
        executable = os.path.join(self.package_folder, "bin", "sh")
        save(
            self,
            executable,
            "#!/bin/sh\nPATH=/usr/local/bin:/usr/bin:/bin\nexport PATH\nexec sh \"$@\"\n",
        )
        os.chmod(executable, 0o755)

    def package_info(self):
        self.cpp_info.bindirs = []
