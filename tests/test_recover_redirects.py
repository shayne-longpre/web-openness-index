"""Exercise complete redirect visits against isolated origins. No DNS or live requests."""

import json
from dataclasses import replace
from datetime import UTC, datetime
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


async def run(recovery: Any, stage: str, *steps: Step) -> list[dict[str, Any]]:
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
    result = await recovery.recover(HOST, stage, pace, transport_factory=Origin)
    assert calls == [url for url, _ in steps]
    assert result["host"] == HOST and result["stage"] == stage
    assert len(result["dispatch"]) == len(calls)
    assert result["end"] != "replay_error"
    assert SECRET not in json.dumps(result)
    return list(result["observations"])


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
