"""One-hop study redirects. A safe destination still needs its own robots permission."""

import re

from web_openness.domains import registrable_domain

# Match the original header, before a URL parser can strip controls or collapse paths.
_HTTPS = re.compile(r"(?i:https)://([a-zA-Z0-9.-]+)(/.*)?", re.ASCII)
_HOME = re.compile(
    r"/(?:(?:index|home)(?:\.html?)?|"
    r"(?:ar|bg|bn|ca|cs|da|de|el|en|es|et|fa|fi|fr|he|hi|hr|hu|id|it|ja|ko|lt|lv|"
    r"ms|nl|no|pl|pt|ro|ru|sk|sl|sr|sv|ta|th|tr|uk|ur|vi|zh)(?:[-_][a-z]{2})?"
    r"(?:/(?:index|home)(?:\.html?)?)?)/?",
    re.ASCII | re.IGNORECASE,
)


def recovery_url(source: str, location: str | None) -> str | None:
    """Accept only the sampled apex and its www, never arbitrary sibling hosts."""
    start = _HTTPS.fullmatch(source)
    if not start or not location:
        return None
    host = start[1].lower()
    path = start[2] or "/"
    if location.startswith("/"):
        target, dest = host, location
    elif match := _HTTPS.fullmatch(location):
        target, dest = match[1].lower(), match[2] or "/"
    else:
        return None
    try:
        domain = registrable_domain(host)
        permitted = {domain, "www." + domain}
        if host not in permitted or target not in permitted or registrable_domain(target) != domain:
            return None
        # The hostname helper validates DNS syntax but accepts malformed ASCII A-labels.
        if "xn--" in domain:
            domain.encode("ascii").decode("idna")
    except ValueError:
        return None
    if (host, path) == (target, dest):
        return None
    if path == "/robots.txt":
        if dest != path:
            return None
    elif path != "/" or (dest != "/" and not _HOME.fullmatch(dest)):
        return None
    return f"https://{target}{dest}"
