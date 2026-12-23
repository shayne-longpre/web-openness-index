"""Exercise complete redirect visits against isolated origins. No DNS or live requests."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from importlib import import_module
from pathlib import Path
from typing import Any

import httpx
import pytest

HOST = "example.org"
ROOT = "https://example.org/"
WWW = "https://www.example.org/"
RULES = ROOT + "robots.txt"
OTHER_RULES = WWW + "robots.txt"
ALLOW = "User-agent: *\nAllow: /"
SECRET = "never-publish-this"
Step = tuple[str, httpx.Response | httpx.TransportError]


@pytest.fixture
def recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    module = import_module("scripts.recover_redirects")
    cease = tmp_path / "cease.txt"
    cease.touch()
    monkeypatch.setattr(module, "OUT", tmp_path / "recovery")
    monkeypatch.setattr(module.first_wave, "OUT", tmp_path / "source")
    monkeypatch.setattr(module.pilot, "CEASE", cease)
    config = replace(module.CONFIG, politeness_db_path=None, request_delay_seconds=0)
    monkeypatch.setattr(module, "CONFIG", config)
    return module


def redirect(url: str) -> httpx.Response:
    return httpx.Response(301, headers={"location": url, "set-cookie": f"id={SECRET}; Path=/"})


def policy(text: str = ALLOW) -> httpx.Response:
    return httpx.Response(200, text=text, headers={"set-cookie": f"id={SECRET}; Path=/"})


def page() -> httpx.Response:
    return httpx.Response(200, html=f"<title>University of Example</title><p>{SECRET}</p>")


async def run(recovery: Any, stage: str, *steps: Step, **options: Any) -> list[dict[str, Any]]:
    """Require exact URL order, one transport per origin, and no credential forwarding."""
    calls: list[str] = []

    class Origin(httpx.MockTransport):
        def __init__(self, pace: object) -> None:
            super().__init__(self.reply)
            self.dispatch: list[str] = []
            self.next_host = 0.0
            self.host: str | None = None

        def reply(self, request: httpx.Request) -> httpx.Response:
            assert request.method == "GET"
            assert request.headers["user-agent"] == recovery.CONFIG.user_agent
            assert not {"cookie", "authorization", "proxy-authorization"} & request.headers.keys()
            if not self.host and calls:
                assert self.next_host == 42.0  # The new transport inherited the prior deadline.
            self.host = self.host or request.url.host
            self.next_host = 42.0
            assert self.host == request.url.host
            expected, response = steps[len(calls)]
            assert str(request.url) == expected
            calls.append(str(request.url))
            self.dispatch.append(datetime.now(UTC).isoformat())
            if isinstance(response, httpx.TransportError):
                raise response
            return response

    pace = recovery.pilot.Pace(recovery.pilot.CEASE.parent)
    result = await recovery.recover(HOST, stage, pace, transport_factory=Origin, **options)
    assert calls == [url for url, _ in steps]
    assert result["host"] == HOST and result["stage"] == stage
    assert len(result["dispatch"]) == len(calls)
    assert result["end"] != "replay_error"
    assert SECRET not in json.dumps(result)
    return list(result["observations"])


@pytest.mark.parametrize("rules", [True, False])
async def test_cross_site_receipt_does_not_authorize_or_probe_destination(
    recovery: Any, rules: bool
) -> None:
    matrix = import_module("scripts.pilot_matrix")
    sources = import_module("scripts.pilot_sources")
    captures: list[dict[str, Any]] = []
    target = "https://www.example.net/" + ("robots.txt" if rules else "")
    steps: list[Step] = (
        [(RULES, redirect(target))] if rules else [(RULES, policy()), (ROOT, redirect(target))]
    )
    observed = await run(recovery, "paired", *steps, captures=captures, expanded_redirects=True)
    assert observed[-1]["redirect_stop"] == "different_site"
    assert "example.net" not in json.dumps(observed)
    last = captures[-1]["requests"][-1]
    assert "safe_redirect" not in last and last["redirect_host"] == "www.example.net"
    visit = sources._visit(captures[-1], "paired")
    row = await matrix.analyze(visit)
    assert row.pop("redirect_host") == "www.example.net"
    assert row["rules_outcome" if rules else "page_outcome"] == "redirect"
    # The remaining access evidence is identical to a legacy, hostless receipt.
    last.pop("redirect_host")
    assert row == await matrix.analyze(visit)
    for bad in ("www.example.org", "www.example.net/#secret", "secret.example.net"):
        last["redirect_host"] = bad
        with pytest.raises(ValueError, match="cross-site redirect"):
            await matrix.analyze(visit)


@pytest.mark.parametrize("delay", [15, 175, 240])
async def test_deferred_page_waits_in_full_or_does_not_dispatch(
    recovery: Any, monkeypatch: pytest.MonkeyPatch, delay: int
) -> None:
    slow = import_module("scripts.pilot_delays")
    waits = []

    async def wait(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(recovery, "SiteClient", partial(recovery.SiteClient, sleep=wait))
    allowed = delay <= slow.CONFIG.max_politeness_wait_seconds
    steps: list[Step] = [(RULES, policy(ALLOW + f"\nCrawl-delay: {delay}"))]
    if allowed:
        steps.append((ROOT, page()))
    rows = await run(recovery, "delay_recovery", *steps, config=slow.CONFIG)
    if allowed:
        assert len(waits) == 1 and delay - 1 < waits[0] <= delay
        assert rows[0]["home"]["result"] == "html"
    else:
        assert not waits and rows[0]["home"]["result"] == "DomainDeferred"


async def test_saved_landing_checks_fresh_policy_and_every_hop(recovery: Any) -> None:
    rows = await run(
        recovery,
        "saved_landing",
        (OTHER_RULES, policy()),
        (WWW + "en", redirect("/en/")),
        (WWW + "en/", page()),
        entry=WWW + "en",
        max_hops=5,
    )
    assert rows[0]["landing"] == "/en/" and rows[0]["home"]["result"] == "html"
    blocked = await run(
        recovery,
        "saved_landing",
        (OTHER_RULES, policy(ALLOW + "\nDisallow: /de")),
        (WWW + "en", redirect("/de/")),
        entry=WWW + "en",
        max_hops=5,
    )
    assert blocked[-1]["end"] == "landing_excluded"
    assert blocked[-1]["denied_url"] == WWW + "de/"
    with pytest.raises(ValueError, match="unreviewed"):
        await run(recovery, "saved_landing", entry="https://elsewhere.org/")


async def test_query_is_part_of_policy_and_exact_landing_on_other_origin(recovery: Any) -> None:
    landing = WWW + "?locale=fr-CA"
    options = dict(expanded_redirects=True, max_hops=2)
    steps = ((RULES, policy()), (ROOT, redirect(landing + "#" + SECRET)))
    denied = await run(
        recovery,
        "v2",
        *steps,
        (OTHER_RULES, policy(ALLOW + "\nDisallow: /?locale=fr-CA$")),
        **options,
    )
    assert denied[-1]["denied_url"] == landing
    allowed = await run(
        recovery, "v2", *steps, (OTHER_RULES, policy()), (landing, page()), **options
    )
    assert allowed[-1]["landing"] == "/?locale=fr-CA"
    assert allowed[-1]["home"]["result"] == "html"


async def test_localized_policy_and_home_are_not_interchangeable(recovery: Any) -> None:
    options = dict(expanded_redirects=True, max_hops=2)
    alias = RULES + "?lang=en"
    steps = ((RULES, redirect("?lang=en")), (alias, policy()), (ROOT, redirect("?lang=en")))
    allowed = await run(recovery, "v2", *steps, (ROOT + "?lang=en", page()), **options)
    assert allowed[-1]["landing"] == "/?lang=en"
    denied = await run(
        recovery,
        "v2",
        (RULES, redirect("?lang=en")),
        (alias, policy("User-agent: *\nDisallow: /")),
        **options,
    )
    assert denied[-1]["end"] == "excluded"


async def test_chain_budget_and_loop_stop_before_next_request(recovery: Any) -> None:
    chain = [(RULES, redirect(OTHER_RULES)), (OTHER_RULES, policy()), (WWW, redirect("/en/"))]
    rows = await run(recovery, "rules", *chain, (WWW + "en/", page()), max_hops=5)
    assert rows[-1]["home"]["result"] == "html"
    loop = await run(recovery, "rules", *chain, (WWW + "en/", redirect("/")), max_hops=5)
    assert loop[-1]["redirect_stop"] == "loop"
    limit = await run(recovery, "rules", *chain, (WWW + "en/", redirect("/de")), max_hops=5)
    assert limit[-1]["redirect_stop"] == "budget"
    short = await run(recovery, "rules", *chain)
    assert short[-1]["redirect_stop"] == "hop_limit"


async def test_discard_sensitive_redirect_but_keep_reason(recovery: Any) -> None:
    rows = await run(recovery, "home", (RULES, policy()), (ROOT, redirect("/en?id=" + SECRET)))
    assert rows[-1]["redirect_stop"] == "query_or_fragment"


@pytest.mark.parametrize("body", ["", "<html>\nUser-agent: *", "OK", "User-agent: *\nDisallow: /"])
async def test_unusual_text_type_does_not_grant_unearned_access(recovery: Any, body: str) -> None:
    r = httpx.Response(200, text=body, headers={"content-type": "application/text"})
    rows = await run(recovery, "rules", (RULES, r))
    assert rows[-1]["end"] == ("excluded" if body.startswith("User-agent") else "rules_unknown")


async def test_rules_switch_requires_real_destination_policy(recovery: Any) -> None:
    rows = await run(
        recovery,
        "rules",
        (RULES, redirect(OTHER_RULES)),
        (OTHER_RULES, policy(ALLOW + "\nUser-agent: GPTBot\nDisallow: /")),
        (WWW, page()),
    )
    observed = next(r for r in rows if r["host"] == "www.example.org")
    assert observed["rules"] == "parsed" and "gptbot" in observed["root_excludes"]
    assert observed["home"]["result"] == "html"
    assert all("home" not in r for r in rows if r["host"] == HOST)


@pytest.mark.parametrize(
    "outcome",
    [
        policy("User-agent: *\nDisallow: /"),
        policy(ALLOW + "\nCrawl-delay: 120"),
        redirect(RULES),
        httpx.Response(403),
        httpx.Response(429),
        httpx.Response(503),
        httpx.Response(200, html="Not a policy"),
        httpx.Response(200, text=ALLOW, headers={"cf-mitigated": "challenge"}),
        httpx.ReadTimeout(SECRET),
    ],
)
async def test_apex_permission_is_not_www_permission(
    recovery: Any, outcome: httpx.Response | httpx.TransportError
) -> None:
    rows = await run(
        recovery, "home", (RULES, policy()), (ROOT, redirect(WWW)), (OTHER_RULES, outcome)
    )
    assert not any(r.get("home", {}).get("result") == "html" for r in rows)


async def test_home_refreshes_both_origins(recovery: Any) -> None:
    rows = await run(
        recovery,
        "home",
        (RULES, policy()),
        (ROOT, redirect(WWW)),
        (OTHER_RULES, httpx.Response(404)),
        (WWW, page()),
    )
    observed = next(r for r in rows if r["host"] == "www.example.org")
    assert observed["rules"] == "missing" and observed["home"]["result"] == "html"


async def test_relative_locale_needs_path_permission(recovery: Any) -> None:
    first = await run(
        recovery,
        "home",
        (RULES, policy("User-agent: *\nDisallow: /fr/")),
        (ROOT, redirect("/fr/")),
    )
    assert not any(r.get("home", {}).get("result") == "html" for r in first)
    second = await run(
        recovery, "home", (RULES, policy()), (ROOT, redirect("/fr/")), (ROOT + "fr/", page())
    )
    assert any(r["host"] == HOST and r.get("home", {}).get("result") == "html" for r in second)
    assert second[-1]["landing"] == "/fr/"


async def test_www_locale_tests_the_exact_path_not_just_the_root(recovery: Any) -> None:
    await run(
        recovery,
        "home",
        (RULES, policy()),
        (ROOT, redirect(WWW + "en/")),
        (OTHER_RULES, policy("User-agent: *\nDisallow: /en")),
    )
    rows = await run(
        recovery,
        "home",
        (RULES, policy()),
        (ROOT, redirect(WWW + "en/")),
        (OTHER_RULES, policy("User-agent: *\nDisallow: /\nAllow: /en/")),
        (WWW + "en/", page()),
    )
    assert rows[-1]["landing"] == "/en/" and rows[-1]["home"]["result"] == "html"


@pytest.mark.parametrize(
    "location",
    [
        ROOT,
        "https://other.org/",
        "https://api.example.org/",
        "//www.example.org/",
        "http://www.example.org/",
        WWW + "?id=" + SECRET,
        "/login",
        "/a/../fr/",
        "/%65n/",
    ],
)
async def test_only_reviewed_destinations_can_trigger_followup(
    recovery: Any, location: str
) -> None:
    await run(recovery, "home", (RULES, policy()), (ROOT, redirect(location)))


async def test_no_second_hop_or_challenge_followup(recovery: Any) -> None:
    await run(recovery, "rules", (RULES, redirect(OTHER_RULES)), (OTHER_RULES, redirect(RULES)))
    await run(
        recovery,
        "home",
        (RULES, policy()),
        (ROOT, httpx.Response(302, headers={"location": WWW, "cf-mitigated": "challenge"})),
    )


async def test_current_response_overrides_the_saved_redirect(recovery: Any) -> None:
    await run(recovery, "home", (RULES, policy("User-agent: *\nDisallow: /")))
    rows = await run(recovery, "home", (RULES, policy()), (ROOT, page()))
    assert any(r["host"] == HOST and r.get("home", {}).get("result") == "html" for r in rows)
    rows = await run(recovery, "rules", (RULES, policy()), (ROOT, page()))
    assert [r["host"] for r in rows] == [HOST]


async def test_cease_list_applies_to_destination_before_its_rules(recovery: Any) -> None:
    recovery.pilot.CEASE.write_text("www.example.org\n")
    await run(recovery, "rules", (RULES, redirect(OTHER_RULES)))


@pytest.mark.parametrize("location", ["source", "recovery"])
async def test_either_stop_file_blocks_all_requests(
    recovery: Any, tmp_path: Path, location: str
) -> None:
    directory = tmp_path / location
    directory.mkdir()
    (directory / "STOP").touch()
    assert await run(recovery, "rules") == []


async def test_ambiguous_location_is_not_selected(recovery: Any) -> None:
    response = httpx.Response(
        301, headers=[("location", OTHER_RULES), ("location", "https://external.example/")]
    )
    await run(recovery, "rules", (RULES, response))


async def test_rules_alias_controls_the_page_and_preserves_the_hop(recovery: Any) -> None:
    captures: list[dict[str, Any]] = []
    alias = ROOT + "static/robots.txt"
    rows = await run(
        recovery,
        "v2",
        (RULES, redirect(alias)),
        (alias, policy()),
        (ROOT, redirect("/us/")),
        (ROOT + "us/", page()),
        max_hops=2,
        expanded_redirects=True,
        captures=captures,
    )
    assert rows[0]["home"]["result"] == "html" and rows[0]["landing"] == "/us/"
    assert captures[0]["rules_redirects"][0]["safe_redirect"] == alias
    initial = captures[0]["requests"][0]
    assert initial["url"] == RULES and initial["final_url"] == alias
    fetch = await recovery.replay_static_pilot.SavedVisit([initial]).get(RULES)
    assert fetch.final_url == alias and fetch.text == ALLOW
    denied = await run(
        recovery,
        "v2",
        (RULES, redirect(alias)),
        (alias, policy("User-agent: *\nDisallow: /")),
        expanded_redirects=True,
    )
    assert denied[0]["end"] == "excluded"


@pytest.mark.parametrize("status", [403, 429, 503])
async def test_refused_rules_alias_cannot_open_a_page(recovery: Any, status: int) -> None:
    alias = ROOT + "robots"
    rows = await run(
        recovery,
        "v2",
        (RULES, redirect(alias)),
        (alias, httpx.Response(status)),
        expanded_redirects=True,
    )
    assert rows[0]["end"] == "rules_unknown"


async def test_localized_redirects_still_require_destination_policy(recovery: Any) -> None:
    alias = WWW + "public/seo/robots.txt"
    landing = WWW + "intl/zh-Hant-TW/"
    route = [
        (RULES, policy()),
        (ROOT, redirect(landing)),
        (OTHER_RULES, redirect(alias)),
    ]
    options = dict(
        expanded_redirects=True, max_hops=2, config=replace(recovery.CONFIG, request_budget=5)
    )
    denied = await run(
        recovery, "v2", *route, (alias, policy("User-agent: *\nDisallow: /intl/")), **options
    )
    assert denied[-1]["end"] == "excluded"
    assert denied[-1]["denied_url"] == landing
    assert not any(r.get("home", {}).get("result") == "html" for r in denied)
    allowed = await run(recovery, "v2", *route, (alias, policy()), (landing, page()), **options)
    assert allowed[-1]["landing"] == "/intl/zh-Hant-TW/"
    assert allowed[-1]["home"]["result"] == "html"


async def test_alias_chain_enforces_joint_limits(recovery: Any) -> None:
    seq = [(RULES, redirect("/robots")), (ROOT + "robots", redirect("/static/robots.txt"))]
    rows = await run(recovery, "v2", *seq, expanded_redirects=True)
    assert rows[0]["redirect_stop"] == "hop_limit"
    rows = await run(
        recovery,
        "v2",
        *seq,
        expanded_redirects=True,
        max_hops=5,
        config=replace(recovery.CONFIG, request_budget=2),
    )
    assert rows[0]["redirect_stop"] == "budget"
    rows = await run(
        recovery,
        "v2",
        seq[0],
        (ROOT + "robots", redirect(RULES)),
        expanded_redirects=True,
        max_hops=5,
    )
    assert rows[0]["redirect_stop"] == "loop"


async def test_directory_relative_hops_obey_the_destination_hosts_rules(recovery: Any) -> None:
    route = [
        (RULES, policy()),
        (ROOT, redirect(WWW + "fr/")),
        (OTHER_RULES, redirect("./.well-known/robots.txt")),
    ]
    alias = WWW + ".well-known/robots.txt"
    locale = (WWW + "fr/", redirect("./index.html#details?private"))
    target = WWW + "fr/index.html"
    opts = dict(
        max_hops=3, expanded_redirects=True, config=replace(recovery.CONFIG, request_budget=6)
    )
    denied = await run(
        recovery,
        "paired",
        *route,
        (alias, policy(ALLOW + "\nDisallow: /fr/index.html")),
        locale,
        **opts,
    )
    assert denied[-1]["end"] == "landing_excluded" and denied[-1]["denied_url"] == target
    allowed = await run(
        recovery, "paired", *route, (alias, policy()), locale, (target, page()), **opts
    )
    assert allowed[-1]["landing"] == "/fr/index.html" and allowed[-1]["home"]["result"] == "html"
    assert "classification" not in allowed[-1]["home"]
    stopped = await run(
        recovery,
        "paired",
        *route,
        (alias, policy()),
        (WWW + "fr/", redirect("./index.html?session=" + SECRET)),
        **opts,
    )
    assert stopped[-1]["redirect_stop"] == "query_or_fragment"


def test_new_wave_only_rechecks_previously_unsupported_paths(
    recovery: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = import_module("scripts.pilot_sources")
    item = dict(host=HOST, review_status="eligible")
    row = dict(sample=HOST, review="eligible", outcome="redirect")
    hop = dict(
        status=302,
        error="TooManyRedirects",
        truncated=False,
        headers={},
        redirect_stop="unapproved_path_or_form",
    )
    visit = dict(host=HOST, requests=[hop])
    monkeypatch.setattr(sources, "primary", lambda t: visit)
    monkeypatch.setattr(sources, "prior_visits", lambda targets: {})
    assert recovery.redirect_candidates([item], [row]) == {HOST: "unapproved_path_or_form"}
    for patch in (
        {"status": 429},
        {"headers": {"cf-mitigated": "challenge"}},
        {"truncated": True},
        {"safe_redirect": WWW},
        {"redirect_stop": "different_site"},
        {"redirect_stop": "query_or_fragment"},
    ):
        visit["requests"] = [{**hop, **patch}]
        assert recovery.redirect_candidates([item], [row]) == {}
    visit["requests"] = [hop]
    recovery.pilot.CEASE.write_text(HOST)
    assert recovery.redirect_candidates([item], [row]) == {}
    with pytest.raises(ValueError, match="inventory"):
        recovery.redirect_candidates([item], [{**row, "sample": WWW}])


async def test_require_manual_control_for_expansion(recovery: Any) -> None:
    for update in ({"max_redirects": 2}, {"transient_retry_limit": 1}):
        with pytest.raises(ValueError, match="manual redirect control"):
            await run(
                recovery, "v2", expanded_redirects=True, config=replace(recovery.CONFIG, **update)
            )


async def test_resume_never_recontacts_a_claimed_host(
    recovery: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    recovery.OUT.mkdir()
    baseline = {HOST: {"host": HOST, "rules": "redirect"}, "ok.org": {"host": "ok.org"}}
    monkeypatch.setattr(recovery, "inventory", lambda: (baseline, {HOST: "rules"}))
    monkeypatch.setattr(recovery, "load_labels", lambda path: {})
    calls = []

    async def fake(host: str, stage: str, pace: object, **kwargs: Any) -> dict[str, Any]:
        calls.append(host)
        return dict(
            host=host,
            stage=stage,
            end="rules_unknown",
            dispatch=[],
            status=[],
            observations=[{"host": host, "rules": "redirect"}],
        )

    monkeypatch.setattr(recovery, "recover", fake)
    await recovery.run(5)
    first = (recovery.OUT / (HOST + ".json.gz")).read_bytes()
    await recovery.run(5)
    assert calls == [HOST]
    assert first == (recovery.OUT / (HOST + ".json.gz")).read_bytes()
    counts = json.loads((recovery.OUT / "coverage.json").read_bytes())
    assert counts["planned"] == 2 and counts["eligible"] == counts["recorded"] == 1


async def test_empty_claim_is_not_retried_or_a_successful_canary(recovery: Any) -> None:
    recovery.OUT.mkdir()
    (recovery.OUT / (HOST + ".json.gz")).touch()
    reports: list[dict[str, Any]] = []
    jobs = {HOST: {"stage": "rules"}}
    await recovery.collect(jobs, recovery.OUT, 5, reports.append)
    assert reports[-1][HOST]["end"] == "interrupted"
    assert reports[-1][HOST]["dispatch"] == []
    with pytest.raises(SystemExit, match="canary"):
        await recovery.collect(jobs, recovery.OUT, 6, reports.append)
