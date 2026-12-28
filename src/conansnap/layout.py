import os
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from conansnap.config.loader import LoadedConfig
from conansnap.platforms.base import PlatformAdapter


@dataclass(frozen=True)
class ExportLayout:
    export_id: str
    output: Path
    staging: Path
    conan_home: Path
    conan_home_is_explicit: bool
    verify_root: Path
    debug_base: Path
    debug_root: Path | None

    @classmethod
    def create(
        cls,
        loaded: LoadedConfig,
        temp_root: Path | None = None,
        platform: PlatformAdapter | None = None,
    ) -> "ExportLayout":
        export_id = uuid.uuid4().hex
        if temp_root is not None:
            selected_temp_root = Path(temp_root)
        elif platform is not None:
            selected_temp_root = platform.temporary_root()
        else:
            selected_temp_root = Path(tempfile.gettempdir())
        selected_temp_root = Path(os.path.abspath(selected_temp_root))

        config = loaded.config
        output = Path(config.output)
        conan_home_is_explicit = config.conan_home.path is not None
        conan_home = (
            Path(config.conan_home.path)
            if config.conan_home.path is not None
            else selected_temp_root / f"conansnap-home-{export_id}"
        )
        debug_base = output.parent / f"{output.name}.conansnap-debug"
        debug_root = debug_base / export_id if config.debug.enabled else None
        if debug_root is not None:
            verify_root = debug_root / "verify work"
        else:
            verify_root = selected_temp_root / f"conansnap verify {export_id}"

        return cls(
            export_id=export_id,
            output=output,
            staging=selected_temp_root / f"conansnap-staging-{export_id}",
            conan_home=conan_home,
            conan_home_is_explicit=conan_home_is_explicit,
            verify_root=verify_root,
            debug_base=debug_base,
            debug_root=debug_root,
        )
