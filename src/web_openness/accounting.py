"""Read the selected batch population without creating or changing a run store."""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import quote


def batch_jobs(path: Path, run_id: str) -> list[dict[str, Any]]:
    uri = f"file:{quote(str(path.resolve()))}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        if connection.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone() is None:
            raise ValueError(f"unknown batch run: {run_id}")
        return [
            dict(row)
            for row in connection.execute(
                "SELECT job_id, target, status, attempts, request_count, snapshot_path, error "
                "FROM jobs WHERE run_id = ? ORDER BY ordinal",
                (run_id,),
            )
        ]
