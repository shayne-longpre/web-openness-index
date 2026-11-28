from pathlib import Path

import pytest

from web_openness.models import DomainSnapshot
from web_openness.schema import load_domain_snapshot_json
from web_openness.storage import write_snapshot


def _snapshot() -> DomainSnapshot:
    path = Path(__file__).parent / "fixtures" / "domain_snapshot_v0.2.0.json"
    return load_domain_snapshot_json(path.read_text())


def test_existing_snapshot_cannot_be_overwritten(tmp_path: Path) -> None:
    snapshot = _snapshot()
    path = write_snapshot(snapshot, tmp_path)
    original = path.read_bytes()
    snapshot.collector_version = "modified"
    with pytest.raises(FileExistsError):
        write_snapshot(snapshot, tmp_path)
    assert path.read_bytes() == original
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("field", ["domain", "run_id"])
@pytest.mark.parametrize(
    "value", ["..", "../escape", "absolute-path", "nested/file", "nested\\file"]
)
def test_snapshot_path_components_cannot_escape_root(
    tmp_path: Path, field: str, value: str
) -> None:
    snapshot = _snapshot()
    if value == "absolute-path":
        value = str(tmp_path / "absolute")
    setattr(snapshot, field, value)
    root = tmp_path / "snapshots"
    with pytest.raises(ValueError, match="path component"):
        write_snapshot(snapshot, root)
    assert not root.exists()
