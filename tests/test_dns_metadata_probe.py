import json
from pathlib import Path
from typing import Any

import dns.message
import dns.resolver
import dns.rrset
import pytest

from web_openness.client import SiteClient
from web_openness.config import ScanConfig
from web_openness.models import Confidence, ObservationOutcome
from web_openness.probes.base import ProbeContext
from web_openness.probes.dns_metadata import (
    DNS_PROVIDER_SUFFIXES,
    HOSTING_PROVIDER_SUFFIXES,
    DNSMetadataInspection,
    DNSMetadataProbe,
    SystemDNSMetadataResolver,
    _DNSLookup,
    _provider_hints,
    _tollbit_record_types,
)

GATEWAYS = json.loads((Path(__file__).parents[1] / "validation/gateway-transfer.json").read_text())


class FakeDNSMetadataResolver:
    def __init__(
        self,
        result: DNSMetadataInspection | None = None,
        error: Exception | None = None,
    ) -> None:
        self.result = result or DNSMetadataInspection()
        self.error = error
        self.calls: list[tuple[str, str, float]] = []

    async def inspect(
        self,
        hostname: str,
        root_domain: str,
        timeout_seconds: float,
    ) -> DNSMetadataInspection:
        self.calls.append((hostname, root_domain, timeout_seconds))
        if self.error is not None:
            raise self.error
        return self.result


def test_route53_nameserver_match_requires_a_real_aws_dns_suffix() -> None:
    assert _provider_hints("ns-100.awsdns-01.com", DNS_PROVIDER_SUFFIXES) == ["amazon_route_53"]
    assert _provider_hints("ns.awsdns-01.com.example.org", DNS_PROVIDER_SUFFIXES) == []
    assert _provider_hints("awsdns-fake.example.org", DNS_PROVIDER_SUFFIXES) == []


def _context(domain: str = "news.example.org") -> ProbeContext:
    config = ScanConfig(timeout_seconds=3.5)
    return ProbeContext(
        domain=domain,
        origin=f"https://{domain}",
        config=config,
        client=SiteClient(config),
    )


@pytest.mark.asyncio
async def test_collects_dns_metadata_and_separates_provider_roles() -> None:
    resolver = FakeDNSMetadataResolver(
        DNSMetadataInspection(
            canonical_name="site.example.edgekey.net",
            nameservers=("ns-100.awsdns-01.com", "ns-200.awsdns-02.net"),
            soa_primary="ns-100.awsdns-01.com",
            tollbit_hostname="tollbit.example.org",
            tollbit_canonical_name="publisher.tollbit.com",
            tollbit_record_types=("A", "CNAME"),
        )
    )
    context = _context()

    values = await DNSMetadataProbe(resolver=resolver).collect(context)

    assert resolver.calls == [("news.example.org", "example.org", 3.5)]
    assert context.client.records == []
    assert context.errors == []
    assert values["network.dns_canonical_name"].value == "site.example.edgekey.net"
    assert values["network.dns_nameservers"].value == [
        "ns-100.awsdns-01.com",
        "ns-200.awsdns-02.net",
    ]
    assert values["network.dns_soa_primary"].value == "ns-100.awsdns-01.com"
    assert values["infrastructure.edge_provider"].value == ["akamai"]
    assert values["infrastructure.edge_service_hints"].value == [
        "akamai_enhanced_tls_edge_hostname"
    ]
    assert values["infrastructure.dns_provider"].value == ["amazon_route_53"]
    assert values["infrastructure.hosting_provider"].value is None
    assert values["agent.tollbit_gateway"].value == {
        "hostname": "tollbit.example.org",
        "record_types": ["A", "CNAME"],
        "canonical_name": "publisher.tollbit.com",
        "nameservers": [],
        "basis": "provider_named_dns",
        "complete": True,
    }
    assert values["agent.tollbit_gateway"].confidence == Confidence.LIKELY


@pytest.mark.asyncio
async def test_absent_dns_hints_are_no_evidence() -> None:
    context = _context("example.org")
    values = await DNSMetadataProbe(
        resolver=FakeDNSMetadataResolver(
            DNSMetadataInspection(tollbit_hostname="tollbit.example.org")
        )
    ).collect(context)

    assert context.errors == []
    assert values.pop("network.dns_cname_chain").value == {"names": [], "complete": True}
    assert all(value.value is None for value in values.values())
    assert all(value.confidence == Confidence.NO_EVIDENCE for value in values.values())
    assert all(value.outcome == ObservationOutcome.NO_EVIDENCE for value in values.values())


@pytest.mark.asyncio
async def test_partial_dns_failure_does_not_discard_other_results() -> None:
    context = _context()
    values = await DNSMetadataProbe(
        resolver=FakeDNSMetadataResolver(
            DNSMetadataInspection(
                nameservers=("ada.ns.cloudflare.com",),
                soa_primary="ada.ns.cloudflare.com",
                tollbit_hostname="tollbit.example.org",
                errors={"canonical_name": "LifetimeTimeout: timed out"},
            )
        )
    ).collect(context)

    assert len(context.errors) == 1
    assert context.errors[0].probe == "dns_metadata"
    assert values["network.dns_canonical_name"].outcome == ObservationOutcome.ERROR
    assert values["infrastructure.edge_provider"].outcome == ObservationOutcome.ERROR
    assert values["infrastructure.hosting_provider"].outcome == ObservationOutcome.ERROR
    assert values["infrastructure.dns_provider"].value == ["cloudflare"]
    assert values["network.dns_soa_primary"].value == "ada.ns.cloudflare.com"


@pytest.mark.asyncio
async def test_total_dns_metadata_failure_is_reported_without_http_requests() -> None:
    context = _context()
    values = await DNSMetadataProbe(
        resolver=FakeDNSMetadataResolver(error=OSError("resolver unavailable"))
    ).collect(context)

    assert context.client.records == []
    assert len(context.errors) == 1
    assert all(value.value is None for value in values.values())
    assert all(value.confidence == Confidence.UNKNOWN for value in values.values())
    assert all(value.outcome == ObservationOutcome.ERROR for value in values.values())


def test_tollbit_a_only_record_is_not_reported_as_a_gateway() -> None:
    assert (
        _tollbit_record_types(
            cname=_DNSLookup(),
            nameservers=_DNSLookup(),
            addresses=_DNSLookup(values=("192.0.2.1",)),
        )
        == ()
    )
    assert _tollbit_record_types(
        cname=_DNSLookup(),
        nameservers=_DNSLookup(values=("ns1.tollbit.com",)),
        addresses=_DNSLookup(values=("192.0.2.1",)),
    ) == ("A", "NS")


@pytest.mark.parametrize(
    "first, final",
    [
        ("publisher.example.net", "edge.tollbit.com"),
        ("edge.tollbit.com", "cdn.example.net"),
    ],
)
async def test_tollbit_name_at_either_end_of_an_alias_chain(
    monkeypatch: pytest.MonkeyPatch, first: str, final: str
) -> None:
    async def query(_resolver: object, name: str, kind: str, _timeout: float) -> _DNSLookup:
        assert kind != "TXT"  # A provider name already corroborates the alias.
        if name == "tollbit.example.org":
            if kind == "CNAME":
                return _DNSLookup((first,))
            if kind == "A":
                return _DNSLookup(("192.0.2.1",), canonical_name=final)
        return _DNSLookup()

    monkeypatch.setattr("web_openness.probes.dns_metadata._query", query)
    item = (await DNSMetadataProbe().collect(_context()))["agent.tollbit_gateway"]
    assert item.value["basis"] == "provider_named_dns"
    assert item.value["canonical_name"] == "edge.tollbit.com"


@pytest.mark.asyncio
@pytest.mark.parametrize("first_hop", [None, "alias.example.net"])
async def test_first_alias_is_not_lost_or_invented_when_a_lookup_fails(
    monkeypatch: pytest.MonkeyPatch,
    first_hop: str | None,
) -> None:
    async def query(_resolver: object, name: str, kind: str, _timeout: float) -> _DNSLookup:
        if name.startswith("tollbit.") or kind != "CNAME":
            return _DNSLookup()
        if name == "example.org" and first_hop:
            return _DNSLookup((first_hop,))
        return _DNSLookup(error="timed out")

    monkeypatch.setattr("web_openness.probes.dns_metadata._query", query)
    values = await DNSMetadataProbe(resolver=SystemDNSMetadataResolver()).collect(
        _context("example.org")
    )
    alias = values["network.dns_canonical_name"]
    assert alias.value == first_hop
    assert alias.outcome == (ObservationOutcome.OBSERVED if first_hop else ObservationOutcome.ERROR)
    assert values["network.dns_cname_chain"].value == {
        "names": [first_hop] if first_hop else [],
        "complete": False,
    }


def test_provider_suffixes_keep_dns_and_hosting_roles_separate() -> None:
    assert _provider_hints(
        ("ns01.netlifydns.com", "ns1.vercel-dns.com"),
        DNS_PROVIDER_SUFFIXES,
    ) == ["netlify_dns", "vercel_dns"]
    assert _provider_hints("site.go-vip.net", HOSTING_PROVIDER_SUFFIXES) == ["wordpress_vip"]


def replay_dns(
    monkeypatch: pytest.MonkeyPatch, domain: str, records: dict[str, Any], txt: dict[str, list[str]]
) -> list[tuple[str, str]]:
    """Run the DNS parser on wire-format records, not preclassified provider objects."""
    gateway = "tollbit." + domain
    calls: list[tuple[str, str]] = []

    async def resolve(
        _resolver: object, hostname: str, kind: str, **kwargs: object
    ) -> dns.resolver.Answer:
        query = dns.message.make_query(hostname, kind)
        reply = dns.message.make_response(query)
        calls.append((hostname, kind))
        values = []
        if hostname == gateway:
            if records.get("rcode") == "NXDOMAIN":
                raise dns.resolver.NXDOMAIN()  # type: ignore[no-untyped-call]
            values = records.get(kind, [])
        elif kind == "TXT":
            assert hostname in (domain, "_tollbit-validation." + domain)
            values = txt.get(hostname, [])
        else:
            assert hostname == domain and kind in {"NS", "CNAME", "SOA"}
        if values:
            reply.answer.append(dns.rrset.from_text(hostname + ".", 60, "IN", kind, *values))
        question = query.question[0]
        answer = dns.message.from_wire(reply.to_wire())
        assert isinstance(answer, dns.message.QueryMessage)
        return dns.resolver.Answer(question.name, question.rdtype, question.rdclass, answer)

    monkeypatch.setattr("dns.asyncresolver.Resolver.resolve", resolve)
    return calls


@pytest.mark.parametrize(
    "case",
    json.loads(
        (Path(__file__).resolve().parents[1] / "validation/tollbit-dns-2026-11-29.json").read_text()
    )["cases"],
    ids=lambda c: c["domain"],
)
async def test_captured_tollbit_answers(
    monkeypatch: pytest.MonkeyPatch, case: dict[str, Any]
) -> None:
    domain = case["domain"]
    gateway = "tollbit." + domain
    # November's recorder did not request TXT. Replay only what it knew.
    calls = replay_dns(monkeypatch, domain, case, {})
    context = _context(domain)
    result = (await DNSMetadataProbe().collect(context))["agent.tollbit_gateway"]
    assert sorted(kind for host, kind in calls if host == gateway) == ["A", "CNAME", "NS"]
    assert not context.client.records and not context.errors
    if case["expected_basis"] is None:
        assert result.value is None and result.outcome == ObservationOutcome.NO_EVIDENCE
    else:
        assert result.value == {
            "hostname": gateway,
            "record_types": ["A", "NS"],
            "canonical_name": None,
            "nameservers": sorted(n.rstrip(".") for n in case["NS"]),
            "basis": case["expected_basis"],
            "complete": True,
        }
        assert result.confidence == Confidence.POSSIBLE


@pytest.mark.parametrize("case", GATEWAYS["cases"], ids=lambda case: case["domain"])
async def test_real_gateway_variants(monkeypatch: pytest.MonkeyPatch, case: dict[str, Any]) -> None:
    domain = case["domain"]
    records = {
        "rcode": "NXDOMAIN" if case["ns"] == "nx" else "NOERROR",
        "NS": GATEWAYS["ns_sets"].get(case["ns"], []),
        "A": ["192.0.2.1"] if case.get("address") else [],
    }
    txt = {domain: ['"tollbit-domain-verification=REDACTED"']} if case.get("root_marker") else {}
    calls = replay_dns(monkeypatch, domain, records, txt)
    context = _context(domain)
    item = (await DNSMetadataProbe().collect(context))["agent.tollbit_gateway"]
    assert not context.client.records and not context.errors and case["scan"]["http"] == 0
    assert item.value == case["scan"]["value"] and item.outcome == case["scan"]["outcome"]
    assert (item.value or {}).get("basis") == case["expected_basis"]
    assert [host for host, kind in calls if kind == "TXT"] == (
        [domain] if case["ns"] == "amazon" else []
    )
    assert "REDACTED" not in item.model_dump_json()


@pytest.mark.parametrize(
    "records,root,alternate,expected",
    [
        ({"A": ["192.0.2.1"]}, ['"tollbit-domain-verification=SECRET"'], [], None),
        (
            {"CNAME": ["edge.example.net."]},
            ['"tollbit-domain-" "verification=SECRET"'],
            [],
            "verification_txt",
        ),
        (
            {"NS": ["ns.example.net."]},
            [],
            ['"tollbit-domain-verification=SECRET"'],
            "verification_txt",
        ),
        (
            {"NS": ["ns.example.net."]},
            ['"tollbit-domain-verification="', '"SECRET"'],
            [],
            "conventional_name_only",
        ),
        (
            {"NS": ["ns.example.net."]},
            ['"not-tollbit-domain-verification=SECRET"'],
            [],
            "conventional_name_only",
        ),
    ],
)
async def test_marker_requires_delegation_and_one_well_formed_record(
    monkeypatch: pytest.MonkeyPatch,
    records: dict[str, list[str]],
    root: list[str],
    alternate: list[str],
    expected: str | None,
) -> None:
    txt = {"example.org": root, "_tollbit-validation.example.org": alternate}
    calls = replay_dns(monkeypatch, "example.org", records, txt)
    context = _context("example.org")
    item = (await DNSMetadataProbe().collect(context))["agent.tollbit_gateway"]
    assert not context.errors
    assert (item.value or {}).get("basis") == expected
    assert "SECRET" not in item.model_dump_json()
    assert sum(kind == "TXT" for _, kind in calls) <= (2 if expected else 0)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "ns,basis,confidence",
    [
        ("ns1.edge.tollbit.com", "provider_named_dns", Confidence.LIKELY),
        ("ns1.tollbit.com.example.org", "conventional_name_only", Confidence.POSSIBLE),
    ],
)
async def test_partial_tollbit_evidence_preserves_uncertainty(
    ns: str, basis: str, confidence: Confidence
) -> None:
    resolver = FakeDNSMetadataResolver(
        DNSMetadataInspection(
            tollbit_hostname="tollbit.example.org",
            tollbit_nameservers=(ns,),
            tollbit_record_types=("NS",),
            errors={"tollbit": "A lookup timed out"},
        )
    )
    context = _context()
    value = (await DNSMetadataProbe(resolver=resolver).collect(context))["agent.tollbit_gateway"]
    assert value.value["basis"] == basis and not value.value["complete"]
    assert value.confidence == confidence and context.errors
