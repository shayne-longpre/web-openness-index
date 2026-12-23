"""The DNS pass is bounded to the reviewed gap list and saves only derived labels."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from web_openness.probes.dns_metadata import DNSMetadataInspection, DNSMetadataProbe


@pytest.fixture
def dns(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.pilot_dns")
    monkeypatch.setattr(module, "OUT", tmp_path / "dns")
    monkeypatch.setattr(module.pairs.sources, "OUT", tmp_path)
    monkeypatch.setattr(module.pairs, "OUT", tmp_path / "pairs")
    monkeypatch.setattr(module.recovery, "OUT", tmp_path / "recovery")
    monkeypatch.setattr(module.pairs.follow, "_paused", lambda: False)
    cease = tmp_path / "cease.txt"
    cease.write_text("tollbit.ceased.org\n")
    monkeypatch.setattr(module.pairs.runner.pilot, "CEASE", cease)
    return module


def test_pinned_plan_skips_previous_dns_even_on_failure(
    dns: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hosts = [f"d{i}.org" for i in range(53)]
    targets = {host: {"host": host} for host in hosts}
    monkeypatch.setattr(dns.pairs, "plan", lambda: (targets, dict.fromkeys(hosts[:51])))
    path = tmp_path / "matrix.jsonl"
    path.write_text(json.dumps(dict(sample=hosts[1], dns_at="2026-12-10T14:25:00Z")) + "\n")
    expected = set(hosts) - {hosts[1]}
    monkeypatch.setattr(
        dns, "PANEL_HASH", hashlib.sha256("\n".join(sorted(expected)).encode()).hexdigest()
    )
    assert set(dns.plan()) == expected
    path.write_text("")
    with pytest.raises(ValueError, match="cohort"):
        dns.plan()


class FakeResolver:
    def __init__(self, failed: bool = False) -> None:
        self.failed = failed
        self.calls: list[str] = []

    async def inspect(
        self, hostname: str, root_domain: str, timeout_seconds: float
    ) -> DNSMetadataInspection:
        self.calls.append(hostname)
        if self.failed:
            raise TimeoutError("failed at 192.0.2.22")
        return DNSMetadataInspection(
            canonical_chain=("rawname.edgekey.net",),
            nameservers=("rawname.cloudflare.com",),
            tollbit_hostname="tollbit." + root_domain,
            tollbit_canonical_name="rawname.tollbit.com",
            tollbit_record_types=("CNAME",),
        )


async def test_derived_only_and_no_error_text(dns: ModuleType) -> None:
    row = await dns.inspect("www.example.org", DNSMetadataProbe(resolver=FakeResolver()))
    cells = row["cells"]
    assert set(cells) == set(dns.KEYS)
    assert cells["infrastructure.edge_provider"]["value"] == ["akamai"]
    assert cells["infrastructure.dns_provider"]["value"] == ["cloudflare"]
    assert cells["infrastructure.hosting_provider"]["status"] == "no_evidence"
    assert cells["agent.tollbit_gateway"]["value"]["basis"] == "provider_named_dns"
    assert "rawname" not in json.dumps(row)
    failed = await dns.inspect("example.org", DNSMetadataProbe(resolver=FakeResolver(True)))
    assert all(cell["status"] == "unknown" for cell in failed["cells"].values())
    assert "192.0.2.22" not in json.dumps(failed)


async def test_dns_gap_pass_includes_old_first_wave_errors_only_once(
    dns: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    hosts = ["old.org", "fresh.org", "complete.org", "optedout.org"]
    targets = {h: dict(host=h, domain=h, review_status="eligible") for h in hosts}
    targets["optedout.org"]["review_status"] = "opt_out"
    monkeypatch.setattr(dns.pairs, "plan", lambda: (targets, {}))
    monkeypatch.setattr(dns, "plan", lambda: {})
    resolver = FakeResolver()
    monkeypatch.setattr(dns, "DNSMetadataProbe", lambda: DNSMetadataProbe(resolver=resolver))

    async def wait(seconds: int) -> None:
        assert seconds == 3

    monkeypatch.setattr(dns.asyncio, "sleep", wait)
    rows = [
        dict(
            sample=h,
            dns_at=datetime.now(UTC).isoformat() if h == "fresh.org" else "2020-01-01T00:00:00Z",
            cells={dns.KEYS[0]: {"status": "no_evidence" if h == "complete.org" else "unknown"}},
        )
        for h in hosts
    ]
    (tmp_path / "matrix.jsonl").write_text("\n".join(map(json.dumps, rows)))
    await dns.run(gaps=True)
    await dns.run(gaps=True)
    assert resolver.calls == ["old.org"]
    assert dns.load()["old.org"]["replaces_at"] == rows[0]["dns_at"]


async def test_one_group_at_a_time_no_repeats_or_holds(
    dns: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = {
        host: dict(host=host, domain=host, review_status=review)
        for host, review in (
            ("example.org", "archive_only"),
            ("example.net", "eligible"),
            ("cease.org", "opt_out"),
            ("ceased.org", "eligible"),
            ("private.org", "eligible"),
        )
    }
    monkeypatch.setattr(dns.pairs, "NO_LIVE", {"private.org"})
    monkeypatch.setattr(dns, "plan", lambda: rows)
    resolver = FakeResolver()
    monkeypatch.setattr(dns, "DNSMetadataProbe", lambda: DNSMetadataProbe(resolver=resolver))
    waits: list[int] = []

    async def wait(seconds: int) -> None:
        waits.append(seconds)

    monkeypatch.setattr(dns.asyncio, "sleep", wait)
    await dns.run()
    assert not dns.OUT.exists()
    dns.OUT.mkdir()
    (dns.OUT / "example.net.json").touch()
    await dns.run(True)
    await dns.run(True)
    assert waits == [3] and resolver.calls == ["example.org"]
    assert set(dns.load()) == {"example.org"}
    (dns.OUT / "unplanned.org.json").touch()
    with pytest.raises(ValueError, match="unexpected"):
        dns.load()


async def test_new_stop_during_wait_prevents_dns(
    dns: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        dns,
        "plan",
        lambda: {
            "example.org": dict(host="example.org", domain="example.org", review_status="eligible")
        },
    )

    async def stop(*_: Any) -> None:
        (dns.OUT / "STOP").touch()

    monkeypatch.setattr(dns.asyncio, "sleep", stop)
    await dns.run(True)
    assert dns.load() == {}


@pytest.fixture
def repairs(dns: ModuleType, monkeypatch: pytest.MonkeyPatch) -> FakeResolver:
    targets = {
        host: dict(host=host, domain=host, review_status="eligible")
        for host in ("failed.org", "partial.org", "later.org", "interrupted.org")
    }
    monkeypatch.setattr(dns, "plan", lambda: targets)
    monkeypatch.setattr(dns, "REPAIR_HASH", hashlib.sha256(b"failed.org").hexdigest())
    resolver = FakeResolver()
    monkeypatch.setattr(dns, "DNSMetadataProbe", lambda: DNSMetadataProbe(resolver=resolver))

    async def wait(delay: float) -> None:
        assert delay == 3

    monkeypatch.setattr(dns.asyncio, "sleep", wait)
    dns.OUT.mkdir()
    for name in targets:
        path = dns.OUT / (name + ".json")
        if name == "interrupted.org":
            path.touch()
            continue
        cells = {k: dict(status="unknown", reason="dns_lookup_failed") for k in dns.KEYS}
        if name == "partial.org":
            cells[dns.KEYS[0]] = {"status": "no_evidence"}
        at = "2026-12-21T00:00:00Z" if name == "later.org" else "2020-01-01T00:00:00Z"
        path.write_text(json.dumps(dict(host=name, at=at, cells=cells)))
    return resolver


async def test_opt_in_repair_preserves_original_and_does_not_repeat(
    dns: ModuleType, repairs: FakeResolver
) -> None:
    original = dns.OUT / "failed.org.json"
    before = original.read_bytes()
    previous = dns.load()
    await dns.run(True)
    assert not repairs.calls
    await dns.run(repair=True)
    await dns.run(repair=True)
    assert repairs.calls == ["failed.org"]
    assert original.read_bytes() == before
    rows = dns.load()
    assert rows["partial.org"] == previous["partial.org"]
    assert rows["later.org"] == previous["later.org"]
    assert rows["failed.org"]["replaces_at"] == previous["failed.org"]["at"]
    assert rows["failed.org"]["cells"][dns.KEYS[0]]["status"] == "observed"
    saved = dns.OUT / "repair" / "failed.org.json"
    saved.write_text(json.dumps(dict(rows["failed.org"], replaces_at="incorrect")))
    with pytest.raises(ValueError, match="invalid DNS repair"):
        dns.load()


async def test_repair_requires_reviewed_old_failures_and_respects_claims(
    dns: ModuleType, repairs: FakeResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = dns.OUT / "repair"
    folder.mkdir()
    (folder / "failed.org.json").touch()
    await dns.run(repair=True)
    assert "replaces_at" not in dns.load()["failed.org"]
    path = dns.OUT / "failed.org.json"
    row = json.loads(path.read_bytes())
    row["cells"][dns.KEYS[2]] = {"status": "observed"}
    path.write_text(json.dumps(row))
    with pytest.raises(ValueError, match="repair cohort"):
        await dns.run(repair=True)
    monkeypatch.setattr(dns, "REVIEWED_BEFORE", datetime.now(UTC) + timedelta(days=1))
    monkeypatch.setattr(dns, "REPAIR_HASH", hashlib.sha256(b"later.org").hexdigest())
    later = dns.OUT / "later.org.json"
    later.write_text(
        json.dumps(dict(json.loads(later.read_bytes()), at=datetime.now(UTC).isoformat()))
    )
    with pytest.raises(ValueError, match="24 hours"):
        await dns.run(repair=True)
    assert not repairs.calls
