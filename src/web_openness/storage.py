import os
import tempfile
from pathlib import Path

from web_openness.models import DomainSnapshot


def write_snapshot(snapshot: DomainSnapshot, root: Path) -> Path:
    """Atomically write a snapshot to a date/domain partition."""

    date_partition = snapshot.completed_at.date().isoformat()
    safe_domain = snapshot.domain.replace(":", "_")
    for component in (safe_domain, snapshot.run_id):
        if component in {"", ".", ".."} or Path(component).name != component or "\\" in component:
            raise ValueError("snapshot domain and run_id must each be a single path component")
    destination = root / date_partition / safe_domain / f"{snapshot.run_id}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = f"{snapshot.model_dump_json(indent=2)}\n"

    descriptor, temporary_name = tempfile.mkstemp(
        dir=destination.parent,
        prefix=f".{snapshot.run_id}.",
        suffix=".tmp",
        text=True,
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        # Publish atomically without replacing an existing immutable snapshot.
        os.link(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)
    return destination
