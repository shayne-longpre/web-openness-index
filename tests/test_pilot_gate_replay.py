"""A matching form action need not put a usable sign-in control in front of the reader."""

import json
import os
from importlib import import_module
from pathlib import Path

import httpx
import pytest

from web_openness.client import SiteClient
from web_openness.config import ScanConfig


@pytest.mark.skipif(os.getenv("WOI_BROWSER_TESTS") != "1", reason="offline Chromium")
async def test_signin_actions_controls_and_hit_testing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    cues = import_module("scripts.pilot_corroboration")
    password = '<input type=password value="private-value">'
    form = '<form action="/signin">Sign in {}</form>'
    cases = {
        "/password": form.format(password),
        "/submit": form.format("<button><span>Log in</span></button>"),
        "/obscured": form.format(password) + "<div style='position:fixed;inset:0'></div>",
        "/below": "<div style='height:200vh'></div>" + form.format("<input autocomplete=username>"),
        "/hidden": "<div style='opacity:0'>" + form.format(password) + "</div>",
        "/not-login": form.format(
            "<input type=email><button>Subscribe</button><input type=hidden>"
            "<fieldset disabled><input type=password></fieldset>"
            "<input autocomplete=username type=checkbox><input type=password readonly>"
            "<input type=password autocomplete=new-password><input type=password form=other>"
            "<button value='Log in'></button><button type=reset>Sign in</button>"
            "<div aria-disabled=true><input type=password></div>"
        ),
    }
    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, headers={"content-type": "text/html"}, text=cases[r.url.path])
    )
    seen = {}
    async with (
        SiteClient(ScanConfig(request_delay_seconds=0), transport=transport) as client,
        cues.ref.paired.chrome.SavedBrowser() as engine,
    ):
        for path in cases:
            page = await client.get("https://www.example.org" + path)
            result = await cues.ref._reference(engine.browser, page, {}, 20, inspect=cues.inspect)
            assert "private-value" not in json.dumps(result)
            seen[path] = result["login"]

    empty = dict(candidate=True, credential=False, button=False, hit=False)
    assert seen["/hidden"] == {**empty, "candidate": False}
    assert seen["/not-login"] == empty
    assert seen["/password"] == {**empty, "credential": True, "hit": True}
    assert seen["/submit"] == {**empty, "button": True, "hit": True}
    assert seen["/obscured"] == seen["/below"] == {**empty, "credential": True}
