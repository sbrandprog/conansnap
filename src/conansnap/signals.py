import signal
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from conansnap.errors import ExportError


@contextmanager
def export_signal_handlers() -> Iterator[None]:
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    signals = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        signals.append(signal.SIGHUP)
    previous: dict[signal.Signals, Any] = {}

    def handle(signum: int, frame: object) -> None:
        del frame
        name = signal.Signals(signum).name
        raise ExportError(f"Export interrupted by {name}")

    try:
        for selected in signals:
            previous[selected] = signal.getsignal(selected)
            signal.signal(selected, handle)
    except (OSError, ValueError) as exc:
        for selected, handler in previous.items():
            signal.signal(selected, handler)
        raise ExportError(f"Failed to install export signal handlers: {exc}") from exc
    try:
        yield
    finally:
        for selected, handler in previous.items():
            signal.signal(selected, handler)
