from abc import ABC, abstractmethod
from pathlib import Path
from types import TracebackType
from typing import Self


class PlatformLock(ABC):
    @abstractmethod
    def acquire(self) -> None:
        pass

    @abstractmethod
    def release(self) -> None:
        pass

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.release()


class PlatformAdapter(ABC):
    @abstractmethod
    def canonical_path(self, path: Path) -> Path:
        pass

    @abstractmethod
    def temporary_root(self) -> Path:
        pass

    @abstractmethod
    def lock_for(self, path: Path) -> PlatformLock:
        pass

    @abstractmethod
    def baseline_environment(self) -> dict[str, str]:
        pass

    @abstractmethod
    def system_path(self) -> tuple[Path, ...]:
        pass
