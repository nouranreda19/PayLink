from pathlib import Path
from uuid import UUID


class SettlementStorage:

    def __init__(
        self,
        directory: str = "data/settlements",
    ):
        self.directory = Path(directory)

    def _get_path(self, file_id: str) -> Path:
        return self.directory / f"{UUID(file_id)}.csv"

    def _get_done_path(self, file_id: str) -> Path:
        return self.directory / f"{UUID(file_id)}.done"

    def _get_published_path(self, file_id: str) -> Path:
        return self.directory / f"{UUID(file_id)}.published"

    def save(self, file_id: str, content: str) -> None:
        self.directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        self._get_path(file_id).write_text(
            content,
            encoding="utf-8",
        )

    def read(self, file_id: str) -> str:
        return self._get_path(file_id).read_text(
            encoding="utf-8",
        )

    def mark_processed(self, file_id: str) -> None:
        self._get_done_path(file_id).touch()

    def is_processed(self, file_id: str) -> bool:
        return self._get_done_path(file_id).exists()

    def mark_event_published(self, file_id: str) -> None:
        self._get_published_path(file_id).touch()

    def is_event_published(self, file_id: str) -> bool:
        return self._get_published_path(file_id).exists()

    def delete(self, file_id: str) -> None:
        self._get_path(file_id).unlink(
            missing_ok=True,
        )

        self._get_done_path(file_id).unlink(
            missing_ok=True,
        )

        self._get_published_path(file_id).unlink(
            missing_ok=True,
        )