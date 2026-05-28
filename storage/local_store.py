from pathlib import Path

from .file_store import FileStore


class LocalFileStore(FileStore):

    def __init__(self, zips_dir: Path, base_url: str):
        self._dir = zips_dir
        self._base_url = base_url.rstrip("/")

    def get_download_url(self, ant_id: str) -> str | None:
        if (self._dir / f"{ant_id}.zip").exists():
            return f"{self._base_url}/files/{ant_id}.zip"
        return None

    def get_local_path(self, filename: str) -> Path | None:
        resolved = (self._dir / filename).resolve()
        try:
            resolved.relative_to(self._dir.resolve())
        except ValueError:
            return None
        if resolved.exists() and resolved.suffix == ".zip":
            return resolved
        return None
