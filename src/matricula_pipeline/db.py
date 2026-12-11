"""SQLite persistence for validated records."""

import sqlite3
from pathlib import Path

from matricula_pipeline.models import VitalRecord


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS records (
                    id INTEGER PRIMARY KEY,
                    record_json TEXT NOT NULL
                )"""
            )

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def save_record(self, record: VitalRecord, record_id: int | None = None) -> int:
        data = VitalRecord.model_validate(record.model_dump()).model_dump_json()
        with self.connect() as connection:
            if record_id is None:
                cursor = connection.execute(
                    "INSERT INTO records (record_json) VALUES (?)", (data,)
                )
                assert cursor.lastrowid is not None
                return cursor.lastrowid
            cursor = connection.execute(
                "UPDATE records SET record_json = ? WHERE id = ?", (data, record_id)
            )
            if cursor.rowcount != 1:
                raise KeyError(record_id)
            return record_id

    def get_record(self, record_id: int) -> VitalRecord | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT record_json FROM records WHERE id = ?", (record_id,)
            ).fetchone()
        return VitalRecord.model_validate_json(row[0]) if row else None

    def list_records(self) -> list[tuple[int, VitalRecord]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT id, record_json FROM records ORDER BY id"
            ).fetchall()
        return [(row[0], VitalRecord.model_validate_json(row[1])) for row in rows]
