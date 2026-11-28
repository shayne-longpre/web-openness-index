import re
from pathlib import Path

from web_openness.signals import SIGNAL_KEYS


def test_signal_table_covers_registry_exactly_once() -> None:
    path = Path(__file__).resolve().parents[1] / "docs" / "signals.md"
    rows = re.findall(r"^\| `([a-z_]+\.[a-z_0-9]+)` \|.*$", path.read_text(), re.MULTILINE)
    assert len(rows) == len(set(rows))
    assert set(rows) == set(SIGNAL_KEYS)
