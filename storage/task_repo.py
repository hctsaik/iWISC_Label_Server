from abc import ABC, abstractmethod


class TaskStatus:
    PENDING  = 0
    CLAIMED  = 1
    COMPLETE = 2


class TaskRepository(ABC):

    @abstractmethod
    def init(self) -> None: ...

    @abstractmethod
    def seed_if_empty(self, now: str) -> int:
        """Insert seed tasks if table is empty. Returns number inserted (0 if skipped)."""
        ...

    @abstractmethod
    def get_pending_tasks(self) -> list[dict]: ...

    @abstractmethod
    def get_task(self, ant_id: str) -> dict | None: ...

    @abstractmethod
    def claim_task(self, ant_id: str, now: str) -> bool:
        """Atomically claim a task. Returns True if claimed, False if already taken."""
        ...

    @abstractmethod
    def submit_result(
        self,
        ant_id: str,
        *,
        platform_task_id: str | None,
        annotation_json: str | None,
        new_classification: str | None,
        annotated_by: str | None,
        now: str,
    ) -> None: ...

    @abstractmethod
    def get_results(self, ant_id: str) -> list[dict]: ...

    @abstractmethod
    def list_all_tasks(self) -> list[dict]: ...

    @abstractmethod
    def reset_all(self, now: str) -> int: ...
