"""End-to-end receipt replay, including unknowns that must not become negatives."""

import hashlib
import json
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = "https://example.org/"


@pytest.fixture
def pilot(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return import_module("scripts.pilot_matrix")


def response(path: str, body: str, status: int = 200, **headers: str) -> dict[str, Any]:
    return {
        "url": ROOT + path,
        "at": "2026-12-19T00:00:00Z",
        "status": status,
        "error": None,
        "truncated": False,
        "sha256": hashlib.sha256(body.encode()).hexdigest() if body else None,
        "text": body,
        "headers": {
            "content-type": "text/plain" if path == "robots.txt" else "text/html",
            **headers,
        },
        "robots_tags": [],
        "cookie_names": [],
    }


def visit(
    *pages: dict[str, Any], rules: str = "User-agent: *\nAllow: /", status: int = 200
) -> dict[str, Any]:
    return dict(
        host="example.org",
        end="home" if pages else "rules_unknown",
        source="test",
        requests=[response("robots.txt", rules, status), *pages],
    )


def test_fixed_benchmark_and_four_additions_are_included(pilot: ModuleType) -> None:
    questions = import_module("scripts.atlas_sections").QUESTIONS
    original = {key for q in questions for key in q["fields"]}
    assert len(original) == 20
    assert len(pilot.KEYS) == len(set(pilot.KEYS)) == 37
    assert original | {
        "human.article_evidence",
        "crawler.reuse_declarations",
        "agent.access_declarations",
        "agent.api_operations",
    } <= set(pilot.KEYS)


@pytest.mark.parametrize("status", [401, 403, 429, 503])
async def test_rules_refusal_is_not_a_page_refusal(pilot: ModuleType, status: int) -> None:
    row = await pilot.analyze(visit(rules="Forbidden", status=status))
    assert not row["rules_known"] and row["page_status"] is None
    assert row["rules_gap"] == f"rules_{status}"
    assert row["page_outcome"] == "not_attempted"
    assert (
        row["rules_outcome"]
        == {
            401: "authentication_required",
            403: "refused",
            429: "rate_limited",
            503: "server_error",
        }[status]
    )
    assert "human.http_access_disposition" not in row["cells"]
    assert "crawler.purpose_policies" not in row["cells"]


@pytest.mark.parametrize(
    ("status", "body", "classification"),
    [
        (404, "Not found", "missing"),
        (410, "Gone", "missing"),
        (200, "", "empty"),
        (200, "\ufeff  # Publisher note\n  # No exclusions", "empty"),
        (200, "User-agent: *\nDisallow:", "parsed"),
        (200, "Sitemap: https://example.org/map.xml", "parsed"),
    ],
)
async def test_missing_is_measurement_not_error(
    pilot: ModuleType, status: int, body: str, classification: str
) -> None:
    row = await pilot.analyze(visit(response("", "Forbidden", 403), rules=body, status=status))
    assert row["rules_outcome"] == classification and row["rules_known"]
    assert row["rules_status"] == status
    assert row["cells"]["crawler.purpose_policies"]["value"]["ai_search"]["disallowed"] == []
    assert row["page_outcome"] == "refused" and row["page_status"] == 403
    assert "human.paywall_detected" not in row["cells"]


@pytest.mark.parametrize(
    ("status", "error", "marker", "outcome"),
    [
        (None, "DNSNoAddress", "", "dns_error"),
        (None, "ReadTimeout", "", "timeout"),
        (None, "RemoteProtocolError", "", "transport_error"),
        (None, "DomainDeferred", "", "local_stop"),
        (301, "TooManyRedirects", "", "redirect"),
        (406, None, "", "not_acceptable"),
        (403, None, "challenge", "challenge"),
        (404, None, "challenge", "challenge"),
        (200, None, "challenge, unknown", "ambiguous_challenge"),
    ],
)
async def test_non_policy_responses_are_classified_not_assumed(
    pilot: ModuleType, status: int | None, error: str | None, marker: str, outcome: str
) -> None:
    source = visit(rules="")
    row = source["requests"][0]
    row.update(error=error, status=status)
    row["headers"]["cf-mitigated"] = marker
    scored = await pilot.analyze(source)
    assert scored["rules_outcome"] == outcome
    assert not scored["rules_known"] and "crawler.purpose_policies" not in scored["cells"]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("User-Agent: *\nDisallow: /", "mislabeled_policy"),
        (
            "User-agent: Other Bot\nDisallow: *key=*\nUser-agent: *\nDisallow: /",
            "mislabeled_policy",
        ),
        ("", "empty_unrecognized"),
        ("<!doctype html>\nUser-agent: *\nDisallow: /", "html_instead"),
        ("<!-- custom failure -->\n<html lang=en>Not found</html>", "html_instead"),
        ("Welcome\nUser-agent: *\nDisallow: /", "unrecognized"),
        ("Disallow: /\nUser-agent: *", "unrecognized"),
        ("User-agent: *\nDisallow: /\n<script>", "unrecognized"),
    ],
)
async def test_policy_recovery_is_strictly_offline(
    pilot: ModuleType, body: str, expected: str
) -> None:
    source = visit(rules=body)
    receipt = source["requests"][0]
    receipt["headers"]["content-type"] = "text/html; charset=utf-8"
    row = await pilot.analyze(source)
    assert row["rules_outcome"] == expected
    assert not row["rules_known"] and row["page_outcome"] == "not_attempted"
    assert receipt["headers"]["content-type"] == "text/html; charset=utf-8"
    finding = row["cells"].get("crawler.purpose_policies")
    if expected == "mislabeled_policy":
        assert finding["source"] == expected
        assert finding["value"]["search"]["disallowed"] == ["googlebot", "bingbot"]
    else:
        assert finding is None
    receipt["truncated"] = True
    truncated = await pilot.analyze(source)
    assert truncated["rules_outcome"] == "truncated"
    assert "crawler.purpose_policies" not in truncated["cells"]


async def test_measurement_callback_must_receive_fresh_address_and_body(pilot: ModuleType) -> None:
    def browser(url: str, html: str) -> dict[str, Any]:
        assert (url, html) == (ROOT, "Fresh")
        return dict(
            mode="live",
            complete=True,
            visible={"login": True},
            webmcp=dict(supported=True, complete=True, registered=0),
        )

    target = dict(host="example.org", domain="example.org", review_status="v2")
    row = await pilot.domain_row(target, previous=visit(response("", "Fresh")), browser=browser)
    assert row["browser"]["mode"] == "live"
    assert row["cells"]["human.rendered_gates"] == {"status": "observed", "value": ["login"]}
    assert row["page_outcome"] == "html" and row["rules_outcome"] == "parsed"


async def test_prohibited_path_and_failed_visit_are_not_page_responses(pilot: ModuleType) -> None:
    target = dict(host="example.org", domain="example.org", review_status="v2")
    source = dict(visit(rules="User-agent: *\nDisallow: /"), end="excluded")
    row = await pilot.domain_row(target, previous=source)
    assert row["rules_outcome"] == "parsed" and row["page_outcome"] == "excluded"
    assert row["cells"]["human.http_access_disposition"]["status"] == "restricted"
    report = pilot.markdown(pilot.summarize([row]))
    assert "| Readable policy | 1 | 0 |" in report
    assert "| Our crawler excluded by rules | 0 | 1 |" in report
    prior = await pilot.domain_row(dict(target, review_status="prior_sample"))
    assert prior["rules_outcome"] == prior["page_outcome"] == "no_receipt"


async def test_block_page_cannot_say_no_paywall_or_tools(pilot: ModuleType) -> None:
    row = await pilot.analyze(visit(response("", "<title>Client Challenge</title>")))
    assert row["outcome"] == "possible_interstitial"
    assert "agent.webmcp_forms" not in row["cells"]
    assert "human.paywall_detected" not in row["cells"]
    assert row["cells"]["crawler.purpose_policies"]["status"] == "observed"


CHALLENGE = (
    "<title>Client Challenge</title><body><div role=alert>Checking your browser</div>"
    "<script>check()</script></body>"
)
CAPTCHA = (
    "<title>Captcha</title><body>Loading<input type=range><script>loadCaptcha()</script></body>"
)
RETIRED = (
    "<title>Service details</title><body><h1>Service details</h1>"
    "<p>The page you&#39;re looking for is no longer active.</p></body>"
)
OUTAGE = (
    "<title>Information | Airline</title><body><h1>Information</h1>"
    "<p>Service is unavailable due to scheduled maintenance.<br>Please try again later.</p></body>"
)
MISSING = "<title>404 - Not Found</title><body>404 - Not Found</body>"

# Reduced structural controls from four HTTP 200 receipts. No publisher tokens.
VALIDATION = (
    "<title>Amazon.co.uk</title><!-- automated access to Amazon -->"
    "<body>Continue<form action=/errors_page/validateCaptcha method=get>"
    "<input type=hidden name=amzn value=x><input type=hidden name=amzn-r value=y>"
    "<button type=submit>Continue</button></form></body>"
)
ANUBIS = (
    "<title>Making sure you're not a bot!</title>"
    '<script id=anubis_challenge type=application/json>{"challenge":{"id":"x"},'
    '"rules":{"algorithm":"test"}}</script>'
    "<body><h1>Making sure you&#8217;re not a bot!</h1><p>Loading</p>"
    "<script type=module id=anubis-main "
    "src=/.within.website/x/cmd/anubis/static/js/main.mjs?v=test></script></body>"
)


@pytest.mark.parametrize(
    "html",
    [
        VALIDATION.replace("automated access", "Manual access"),
        VALIDATION.replace("Amazon.co.uk", "About validating forms"),
        VALIDATION.replace("/errors_page/", "https://example.org/errors_page/"),
        VALIDATION.replace("name=amzn-r", "name=search"),
        VALIDATION.replace("<form ", "<form hidden "),
        VALIDATION.replace("<button ", "<button disabled "),
        VALIDATION.replace("<button ", "<button formaction=/submit "),
        VALIDATION.replace("</form>", ""),
        VALIDATION.replace("Continue<form", "More " * 200 + "<form"),
        ANUBIS.replace("Loading", "<article>How this works</article>"),
        ANUBIS.replace("<h1>", "<h1 hidden>"),
        ANUBIS.replace("anubis_challenge", "other"),
        ANUBIS.replace('"challenge"', '"example"'),
        ANUBIS.replace('{"algorithm":"test"}', "null"),
        ANUBIS.replace('{"algorithm":"test"}', "bad json"),
        ANUBIS.replace("main.mjs", "other.mjs"),
        ANUBIS.replace("<script type=module", "<script hidden type=module"),
    ],
)
async def test_challenge_lookalikes_are_not_full_page_stops(pilot: ModuleType, html: str) -> None:
    page = await pilot.SavedVisit([response("", html)]).get(ROOT)
    assert pilot.notice(page, rules=False) is None


@pytest.mark.parametrize("html", [ANUBIS, VALIDATION])
async def test_new_visit_does_not_measure_a_challenge_as_content(
    pilot: ModuleType, html: str
) -> None:
    raw = dict(visit(response("", html)), source="paired")
    target = dict(host="example.org", domain="example.org", url=ROOT, review_status="v3")
    row = await pilot.domain_row(
        target, previous=raw, browser=lambda *_: pytest.fail("unexpected view")
    )
    assert row["page_outcome"] == "html_challenge"
    assert row["cells"]["human.source_text"]["status"] not in pilot.MEASURED


@pytest.mark.parametrize(
    ("html", "prior", "redirected"),
    [(VALIDATION, True, False), (VALIDATION, False, False), (ANUBIS, False, True)],
)
async def test_challenge_replay_preserves_cells_and_checks_identity(
    pilot: ModuleType, monkeypatch: pytest.MonkeyPatch, html: str, prior: bool, redirected: bool
) -> None:
    replay = import_module("scripts.pilot_stop_replay")
    raw = visit(response("en/" if redirected else "", html))
    raw["source"] = "wave-1-redirects" if prior else "crux-wave-1"
    if redirected:
        raw["redirects"] = [dict(response("", "", 301), safe_redirect=ROOT + "en/")]
    target = dict(host="example.org", domain="example.org", url=ROOT, review_status="eligible")
    if prior:
        target["review_status"] = "prior_sample"
    targets = {"example.org": target}
    monkeypatch.setattr(replay.sources, "primary", lambda t: None if prior else raw)
    monkeypatch.setattr(replay.sources, "prior_visits", lambda ts: {"example.org": raw})
    original = await pilot.domain_row(target, previous=raw)
    row = dict(sample="example.org", domain="example.org", project=original)
    panel = [row]
    assert await replay.rescore(panel, targets) == {"html_challenge": 1}
    current = panel[0]["project"]
    assert original["page_outcome"] == current["stop_evidence"]["previous"] == "html"
    assert current["page_outcome"] == "html_challenge" and current["page_status"] == 200
    assert current["cells"] == original["cells"] and len(current["cells"]) == 37
    assert current["stop_evidence"]["sha256"] == original["html_sha256"]
    assert not await replay.rescore(panel, targets)
    assert not await replay.rescore([dict(row, followup={"measurement": {}})], targets)
    stale = dict(row, project=dict(original, html_sha256="wrong"))
    with pytest.raises(ValueError):
        await replay.rescore([stale], targets)
    if redirected:
        raw["redirects"][0]["safe_redirect"] = ROOT + "other/"
    else:
        raw["requests"][-1]["text"] = "different bytes"
    with pytest.raises(ValueError):
        await replay.rescore([row], targets)


def rules_notice(html: str) -> dict[str, Any]:
    raw = visit(rules="<html>" + html + "</html>")
    raw["requests"][0]["headers"]["content-type"] = "text/html"
    return raw


@pytest.mark.parametrize(
    ("markup", "expected"),
    [
        (RETIRED, "html_retired"),
        (OUTAGE, "html_unavailable"),
        (MISSING, "html_not_found"),
        (CHALLENGE, "html_challenge"),
        (CAPTCHA, "html_captcha"),
    ],
)
async def test_html_stop_at_rules_is_neither_permission_nor_a_page_answer(
    pilot: ModuleType, markup: str, expected: str
) -> None:
    raw = rules_notice(markup)
    row = await pilot.analyze(raw)
    assert row["rules_status"] == 200 and row["rules_outcome"] == expected
    assert not row["rules_known"] and row["page_outcome"] == "not_attempted"
    assert not row["cells"].keys() & {"crawler.purpose_policies", "human.http_access_disposition"}
    raw["requests"][0]["truncated"] = True
    assert (await pilot.analyze(raw))["rules_outcome"] == "truncated"


@pytest.mark.parametrize(
    "markup",
    [
        RETIRED.replace("<p>", "<p hidden>"),
        RETIRED.replace("<p>", "<blockquote><p>").replace("</p>", "</p></blockquote>"),
        RETIRED.replace("<p>", "<article><p>").replace("</p>", "</p></article>"),
        OUTAGE.replace("Please try again later.", "We can help you prevent this."),
        OUTAGE.replace("<h1>Information", "<h1>Archive"),
        MISSING.replace("Not Found</body>", "Not Found in the logs</body>"),
        CHALLENGE.replace("role=alert", "aria-hidden=true"),
        CHALLENGE.replace("check()", ""),
        CAPTCHA.replace("type=range", "type=hidden"),
        CAPTCHA.replace("loadCaptcha()", "loadArticle()"),
        CAPTCHA.replace("<script>", '<script type="application/ld+json">'),
        CAPTCHA.replace("<input", "<input disabled"),
    ],
)
async def test_description_or_inert_marker_is_not_an_explicit_stop(
    pilot: ModuleType, markup: str
) -> None:
    assert (await pilot.analyze(rules_notice(markup)))["rules_outcome"] == "html_instead"


@pytest.mark.parametrize(
    ("markup", "code"), [(CHALLENGE, "html_challenge"), (CAPTCHA, "html_captcha")]
)
async def test_html_challenge_on_the_page_has_no_ordinary_content_answers(
    pilot: ModuleType, markup: str, code: str
) -> None:
    row = await pilot.analyze(visit(response("", markup)))
    assert row["page_status"] == 200 and row["page_outcome"] == code
    assert row["rules_known"] and "human.paywall_detected" not in row["cells"]
    assert row["cells"]["infrastructure.challenge_response"]["status"] == "no_evidence"


async def test_stop_replay_binds_the_actual_visit_and_keeps_the_original(
    pilot: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    replay = import_module("scripts.pilot_stop_replay")
    raw = rules_notice(RETIRED)
    raw["source"] = "crux-wave-1"
    target = dict(host="example.org", domain="example.org", url=ROOT, review_status="eligible")
    targets = {"example.org": target}
    monkeypatch.setattr(replay.sources, "primary", lambda t: raw)
    original = await pilot.domain_row(target, previous=raw)
    original["rules_outcome"] = "html_instead"
    row = dict(sample="example.org", domain="example.org", project=original)
    panel = [row]
    assert await replay.rescore(panel, targets) == {"html_retired": 1}
    current = panel[0]["project"]
    assert current["cells"] == original["cells"] and original["rules_outcome"] == "html_instead"
    assert current["rules_status"] == 200 and current["rules_outcome"] == "html_retired"
    assert current["stop_evidence"]["sha256"] == raw["requests"][0]["sha256"]
    assert not await replay.rescore(panel, targets)
    assert not await replay.rescore([dict(row, followup={"measurement": {}})], targets)
    raw["requests"][0]["sha256"] = "wrong"
    with pytest.raises(ValueError, match="cannot be verified"):
        await replay.rescore([row], targets)
    raw["requests"][0]["at"] = "2026-12-20T00:00:00Z"
    with pytest.raises(ValueError, match="differs from"):
        await replay.rescore([row], targets)


async def test_verified_negative_vs_untested_tool(pilot: ModuleType) -> None:
    def partial(*_: object) -> dict[str, Any]:
        return dict(
            mode="offline_replay",
            complete=False,
            visible={"login": True},
            webmcp=dict(supported=True, complete=False, registered=0),
        )

    row = await pilot.analyze(visit(response("", "<main>Hello world</main>")), browser=partial)
    cells = row["cells"]
    assert cells["agent.webmcp_forms"]["status"] == "no_evidence"
    assert cells["agent.webmcp_runtime"]["status"] == "unknown"
    assert cells["human.rendered_gates"]["status"] == "partial"
    assert cells["agent.api_operations"]["status"] == "not_applicable"
    assert cells["agent.tool_submission"]["status"] == "not_applicable"
    assert cells["human.article_evidence"]["status"] == "unknown"


async def test_typed_detail_is_not_backfilled_into_earlier_visits(pilot: ModuleType) -> None:
    saved = visit(response("", '<a href="/products/shirt-blue">Shirt</a>'))
    work = response("products/shirt-blue", "<main>Blue shirt</main>")
    old = await pilot.analyze(saved, dict(selection_version=2))
    assert old["selection"]["selection"] == "no_candidates"
    assert "kind" not in old["selection"]
    with pytest.raises(ValueError, match="frozen candidate"):
        await pilot.analyze(saved, dict(selection_version=2, work=work, end="work"))
    new = await pilot.analyze(saved, dict(selection_version=3, work=work, end="work"))
    assert new["selection"]["kind"] == "product"
    assert new["work"]["cells"]["human.article_evidence"]["status"] == "unknown"
    with pytest.raises(ValueError, match="frozen candidate"):
        await pilot.analyze(
            saved, dict(selection_version=3, work=response("other", "x"), end="work")
        )


async def test_same_path_not_whole_domain_and_work_separation(pilot: ModuleType) -> None:
    path = "news/story-about-the-ocean"
    home = response("", f'<article><h2><a rel="bookmark" href="/{path}">Ocean</a></h2></article>')
    rules = "User-agent: GPTBot\nDisallow: /news/\nUser-agent: *\nAllow: /"
    work = response(
        path,
        "<article><p>Our story about the ocean.</p></article>"
        '<meta name="robots" content="noindex">',
    )
    record = visit(home, rules=rules)
    row = await pilot.analyze(record, {"work": work, "end": "complete"})
    delta = row["cells"]["crawler.work_policy_delta"]["value"]
    assert delta["new_exclusions"] == ["gptbot"]
    assert row["cells"]["crawler.page_directives"]["status"] == "no_evidence"
    assert row["work"]["cells"]["crawler.page_directives"]["status"] == "observed"
    assert row["work"]["cells"]["human.article_evidence"]["value"]["prose"] == "short"
    with pytest.raises(ValueError, match="frozen candidate"):
        await pilot.analyze(
            record, {"work": response("different", "Wrong page"), "end": "complete"}
        )


@pytest.mark.parametrize(
    ("html", "status", "reason"),
    [
        ("Readable news and commentary. " * 5, "not_applicable", "no_eligible_static_link"),
        ('<script src="/bundle.js"></script>', "unknown", "insufficient_static_content"),
        ('<meta name="robots" content="nofollow">', "restricted", "page_nofollow"),
        ('<base href="https://different.org/">', "unknown", "selection_unavailable"),
    ],
)
async def test_selection_is_not_a_negative_policy_result(
    pilot: ModuleType, html: str, status: str, reason: str
) -> None:
    row = await pilot.analyze(visit(response("", html)))
    assert row["cells"]["crawler.work_policy_delta"] == {"status": status, "reason": reason}


@pytest.mark.parametrize(
    ("landing", "padding"), [("en/", 0), ("intl/zh-Hant-TW/", 0), ("", 1_510_000)]
)
async def test_extended_selection_never_authorizes_a_request(
    pilot: ModuleType, landing: str, padding: int
) -> None:
    html = " " * padding + '<a rel="bookmark" href="articles/story">Story</a>'
    page = response(landing, html)
    path = landing + "articles/story"
    rules = f"User-agent: *\nAllow: /\nUser-agent: GPTBot\nDisallow: /{path}"
    source = visit(page, rules=rules)
    row = await pilot.analyze(source)
    assert row["cells"]["crawler.work_policy_delta"]["value"] == {
        "new_exclusions": ["gptbot"],
        "lifted_exclusions": [],
        "comparison_only": True,
    }
    with pytest.raises(ValueError, match="frozen candidate"):
        await pilot.analyze(source, {"work": response(path, "Unapproved page")})


async def test_redirect_markers_are_not_mistaken_for_landing_content(pilot: ModuleType) -> None:
    page = response("en/", "<main>Home</main>")
    hop = {
        **response("", "", 302, **{"cf-ray": "marker"}),
        "error": "TooManyRedirects",
        "safe_redirect": page["url"],
        "robots_tags": ["noindex"],
    }
    source = import_module("scripts.pilot_sources")._visit(visit(hop, page), "test")
    row = await pilot.analyze(source)
    assert row["redirect_statuses"] == [302] and row["page_status"] == 200
    assert row["cells"]["infrastructure.cdn"]["value"] == ["cloudflare"]
    assert row["cells"]["crawler.page_directives"]["status"] == "no_evidence"
    assert "safe_redirect" not in json.dumps(row)
    hop["safe_redirect"] = ROOT + "other"
    with pytest.raises(ValueError, match="inconsistent redirect"):
        await pilot.analyze(source)


async def test_partial_page_preserves_positives_not_absences(pilot: ModuleType) -> None:
    head = (
        '<html><head><meta name="robots" content="noindex">'
        '<link rel="alternate" href="/feed" type="application/rss+xml">'
    )
    page = {**response("", head + "</head><body>..."), "truncated": True}
    cells = (await pilot.analyze(visit(page)))["cells"]
    assert cells["metadata.feeds"]["status"] == "partial"
    assert cells["crawler.page_directives"]["value"] == {"meta": {"robots": ["noindex"]}}
    assert "human.paywall_detected" not in cells and "agent.webmcp_forms" not in cells
    cut = {**response("", head), "truncated": True}
    assert "metadata.feeds" not in (await pilot.analyze(visit(cut)))["cells"]
    denied = {**response("", "Denied", 403), "robots_tags": ["GPTBot: noindex"]}
    cells = (await pilot.analyze(visit(denied)))["cells"]
    assert cells["crawler.page_directives"] == {
        "status": "partial",
        "reason": "header_only",
        "value": {"header": {"gptbot": ["noindex"]}},
    }


async def test_malformed_link_does_not_hide_independent_html_results(pilot: ModuleType) -> None:
    page = response("", '<form toolname="ask" tooldescription="Ask"></form>', link="x" * 4096)
    cells = (await pilot.analyze(visit(page)))["cells"]
    assert cells["agent.access_declarations"]["status"] == "unknown"
    assert cells["agent.webmcp_forms"] == {"status": "observed", "value": 1}
    assert cells["agent.webmcp_reference"]["status"] == "no_evidence"
    incomplete = response("", "<template>unfinished")
    cells = (await pilot.analyze(visit(incomplete)))["cells"]
    assert cells["agent.webmcp_forms"]["status"] == "unknown"
    assert cells["agent.tool_submission"] == {"status": "unknown", "reason": "incomplete_source"}


async def test_unsupported_browser_cannot_rule_out_tools(pilot: ModuleType) -> None:
    def unsupported(*_: object) -> dict[str, Any]:
        return dict(complete=True, visible={}, webmcp=dict(supported=False, complete=True))

    row = await pilot.analyze(visit(response("", "<p>News</p>")), browser=unsupported)
    for key in ("agent.webmcp_runtime", "agent.tool_capabilities"):
        assert row["cells"][key] == {"status": "unknown", "reason": "unsupported_browser"}


async def test_held_site_does_not_become_an_observed_zero(pilot: ModuleType) -> None:
    target = dict(host="example.org", domain="example.org", review_status="archive_only")
    row = await pilot.domain_row(target)
    assert len(row["cells"]) == 37 and row["measured"] == 0
    assert {c["status"] for c in row["cells"].values()} == {"not_attempted"}
    summary = pilot.summarize([row])
    assert summary["statuses"] == {"not_attempted": 37}
    assert "0 of 1 domains" in pilot.markdown(summary)
    with pytest.raises(ValueError, match="duplicate"):
        pilot.summarize([row, row])


async def test_private_values_stay_in_receipts_not_the_matrix(pilot: ModuleType) -> None:
    html = (
        '<link rel="alternate" type="application/rss+xml" href="/private-url">'
        '<form toolname="searchThings" tooldescription="secret-name">Private text</form>'
    )
    row = await pilot.analyze(visit(response("", html)))
    assert row["cells"]["metadata.feeds"]["value"] == 1
    assert row["cells"]["agent.tool_capabilities"]["value"]["forms"] == {"search": 1}
    for secret in ("private-url", "secret-name", "Private text", "searchThings"):
        assert secret not in json.dumps(row)


@pytest.mark.parametrize("work", [False, True])
async def test_content_after_early_size_limit_is_checked_only_if_complete(
    pilot: ModuleType,
    work: bool,
) -> None:
    html = "<!--" + "x" * 510_000 + "--><article><p>Short prose.</p></article>"
    page = response("news/story" if work else "", html)
    source = {**visit(page), "source": "followup" if work else "crux-wave-1"}
    good = await pilot.analyze(source, work=work)
    assert good["cells"]["human.article_evidence"]["value"]["prose"] == "short"
    page["truncated"] = True
    bad = await pilot.analyze(source, work=work)
    assert "human.article_evidence" not in bad["cells"]


async def test_redirect_is_measured_but_destination_is_not(pilot: ModuleType) -> None:
    page = {**response("", "", status=301), "error": "TooManyRedirects"}
    row = await pilot.analyze(visit(page))
    assert row["cells"]["human.http_access_disposition"]["value"] == "redirect"
    assert row["cells"]["human.rate_limited"]["value"] is False
    assert "human.source_text" not in row["cells"]


async def test_replay_preserves_an_exclusion_after_a_redirect(pilot: ModuleType) -> None:
    target = dict(host="example.org", domain="example.org", review_status="v2")
    denied = ROOT + "es-419/"
    hop = {**response("", "", 302), "error": "TooManyRedirects", "safe_redirect": denied}
    source = dict(
        visit(hop, rules="User-agent: *\nDisallow: /es-419/"),
        end="landing_excluded",
        denied_url=denied,
    )
    row = await pilot.domain_row(target, previous=source)
    assert row["page_outcome"] == "excluded" and row["outcome"] == "landing_excluded"
    assert row["page_status"] == 302
    assert row["cells"]["human.http_access_disposition"]["value"] == "redirect"
    assert row["cells"]["human.paywall_detected"]["status"] == "restricted"
    assert denied not in json.dumps(row)
    for invalid in (
        dict(source, denied_url=ROOT + "other/"),
        dict(source, requests=visit(hop)["requests"]),
        dict(source, requests=[source["requests"][0], dict(hop, truncated=True)]),
    ):
        with pytest.raises(ValueError, match="unverified landing"):
            await pilot.analyze(invalid)


async def test_one_registration_is_evidence_even_with_missing_dependencies(
    pilot: ModuleType,
) -> None:
    def partial(*_: object) -> dict[str, Any]:
        return dict(
            mode="offline_replay",
            complete=False,
            visible={},
            webmcp=dict(supported=True, complete=False, registered=1, capabilities={"ask": 1}),
        )

    row = await pilot.analyze(visit(response("", "<main>Hi</main>")), browser=partial)
    assert row["cells"]["agent.webmcp_runtime"]["status"] == "observed"
    assert row["cells"]["agent.tool_capabilities"]["value"]["registered"] == {"ask": 1}
    assert row["cells"]["human.rendered_gates"]["status"] == "unknown"
