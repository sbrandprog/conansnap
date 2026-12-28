import os
import signal

import pytest

from conansnap.errors import ExportError
from conansnap.signals import export_signal_handlers


def test_export_signal_handlers_raise_export_error_and_restore_previous() -> None:
    previous = signal.getsignal(signal.SIGTERM)

    def previous_handler(signum: int, frame: object) -> None:
        pass

    signal.signal(signal.SIGTERM, previous_handler)
    try:
        with pytest.raises(ExportError, match="SIGTERM"):
            with export_signal_handlers():
                os.kill(os.getpid(), signal.SIGTERM)
        assert signal.getsignal(signal.SIGTERM) is previous_handler
    finally:
        signal.signal(signal.SIGTERM, previous)
