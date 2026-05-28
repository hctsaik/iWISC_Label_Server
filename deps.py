from storage.task_repo import TaskRepository
from storage.file_store import FileStore

_task_repo: TaskRepository | None = None
_file_store: FileStore | None = None


def configure(task_repo: TaskRepository, file_store: FileStore) -> None:
    global _task_repo, _file_store
    _task_repo = task_repo
    _file_store = file_store


def get_task_repo() -> TaskRepository:
    if _task_repo is None:
        raise RuntimeError("TaskRepository not configured — call deps.configure() first")
    return _task_repo


def get_file_store() -> FileStore:
    if _file_store is None:
        raise RuntimeError("FileStore not configured — call deps.configure() first")
    return _file_store
