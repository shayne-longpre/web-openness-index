"""What did each request return? Separate this from permission and page content."""

import re

from web_openness.probes.provider_signals import challenge_actions
from web_openness.probes.response import _access_disposition

if __package__:
    from .pilot_notices import notice
else:
    from pilot_notices import notice


def _response(response):
    """Only a complete, ordinary HTTP 200 proceeds to content classification."""
    status = response.status_code
    actions = challenge_actions(response)
    if actions is None or len(actions) > 1:
        return "ambiguous_challenge"
    if actions:
        return actions[0]["type"]
    if status in {301, 302, 303, 307, 308}:
        return "redirect"  # A bounded client may also record a redirect-limit error.
    if response.error or status is None:
        code = (response.error or "").partition(":")[0]
        if code.startswith("DNS"):
            return "dns_error"
        if code in {"DomainDeferred", "URLSafetyError", "NonPublicAddress"}:
            return "local_stop"
        return "timeout" if code.endswith("Timeout") else "transport_error"
    if response.truncated:
        return "truncated"
    if status in {404, 410}:
        return "missing"
    if status == 403:
        return "refused"
    if status == 406:
        return "not_acceptable"
    if status != 200:
        return _access_disposition(status) if status >= 400 else "other_http"
    return None


def _plain_policy(text):
    """Strict exception for mislabeled text, not a search for rules embedded in HTML."""
    if any(c in text for c in ("<", ">", "\x00", "\ufffd")):
        return False
    agent = rule = False
    for raw in text.splitlines():
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep:
            return False
        # Publishers use multiword product names and leading wildcards. Keep
        # their literal spelling and let the regular robots parser resolve it.
        if key == "user-agent" and re.fullmatch(r"\*|[a-zA-Z0-9_. -]+", value):
            agent = True
        elif (
            key in {"allow", "disallow"}
            and agent
            and (
                not value or value.startswith("/") or (key == "disallow" and value.startswith("*"))
            )
        ):
            rule = True
        elif key != "sitemap" or not value.startswith(("http://", "https://")):
            return False
    return rule


def rules_outcome(response, parsed):
    if outcome := _response(response):
        return outcome
    text = response.decoded_text()
    if text is None:
        return "undecodable"
    text = text.lstrip("\ufeff")
    if parsed:
        return (
            "parsed"
            if any(line.partition("#")[0].strip() for line in text.splitlines())
            else "empty"
        )
    if not text.strip():
        return "empty_unrecognized"
    mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    if mime == "text/html" and _plain_policy(text):
        return "mislabeled_policy"
    if re.search(r"<(?:!doctype\s+html|html|head|body)\b", text, re.I):
        return notice(response, rules=True) or "html_instead"
    return "unrecognized"


def page_outcome(page, outcome):
    if page is None:
        return "excluded" if outcome in {"excluded", "landing_excluded"} else "not_attempted"
    return _response(page) or outcome
