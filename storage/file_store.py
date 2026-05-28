from abc import ABC, abstractmethod
from pathlib import Path


class FileStore(ABC):

    @abstractmethod
    def get_download_url(self, ant_id: str) -> str | None: ...

    def get_local_path(self, filename: str) -> Path | None:
        """Return a local filesystem path for direct file serving, or None if not applicable."""
        return None
