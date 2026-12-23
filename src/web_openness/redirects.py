"""Study navigation boundaries. Every permitted landing still needs robots permission."""

import re
from urllib.parse import urlsplit

from web_openness.domains import registrable_domain

# Match the original header, before a URL parser can strip controls or collapse paths.
_HTTPS = re.compile(r"(?i:https)://([a-zA-Z0-9.-]+)(/.*)?", re.ASCII)
_DEFAULT_PORT = re.compile(r"(?i:https)://([a-zA-Z0-9.-]+):443(/.*)?", re.ASCII)
_LANGUAGE = (
    r"(?:ar|bg|bn|ca|cs|da|de|el|en|es|et|fa|fi|fr|he|hi|hr|hu|id|is|it|ja|ko|lt|lv|"
    r"ms|nl|no|pl|pt|ro|ru|sk|sl|sr|sv|ta|th|tr|uk|ur|vi|zh)"
)
_INDEX = r"(?:index|home)(?:\.html?|\.php|\.aspx?)?"
_HOME = re.compile(
    rf"/(?:{_INDEX}|(?:{_LANGUAGE}(?:[-_][a-z]{{2}})?|"
    rf"(?:global|intl|international|[a-z]{{2}})/{_LANGUAGE})(?:/{_INDEX})?)/?",
    re.ASCII | re.IGNORECASE,
)
_REGION = r"(?!(?:ad|go|me|my|up)\b)[a-z]{2}"
# Localized homes include language-script-region (zh-Hant-TW) and numeric regions (es-419).
_LOCALE = rf"(?:{_LANGUAGE}(?:[-_][a-z]{{4}})?(?:[-_](?:[a-z]{{2}}|[0-9]{{3}}))?|{_REGION})"
_LANGUAGE_QUERY = re.compile(
    rf"(?:lang|language|locale|hl)={_LANGUAGE}(?:[-_][a-z]{{4}})?(?:[-_](?:[a-z]{{2}}|[0-9]{{3}}))?",
    re.ASCII | re.IGNORECASE,
)
_LANDING = (
    r"(?:default|welcome|main|home-?page|home|index|shop|store|web|news|portal|site|"
    r"front-?page|start|startseite|accueil|inicio|portada|pagina-inicial)"
    r"(?:\.s?html?|\.php|\.aspx?|\.jsp|\.cfm)?"
)
_PUBLIC = re.compile(
    rf"/(?:(?:(?:global|intl|international|worldwide|{_REGION})/)?"
    rf"{_LOCALE}(?:/{_LANDING}|/{_LANGUAGE}|\.s?html?)?|{_LANDING}(?:/{_LOCALE})?)/?",
    re.ASCII | re.IGNORECASE,
)
# Only explicit policy filenames in recognized publishing directories, not arbitrary URLs.
_RULE_DIR = (
    rf"(?:static|assets|public|files|content|seo|sitemaps?|robots|\.well-known|"
    rf"cdn|metadata|{_LOCALE})"
)
_RULE_NAME = rf"(?:www|prod|production|default|global|{_LOCALE})"
_RULES = re.compile(
    rf"/(?:{_RULE_DIR}/){{0,2}}robots(?:\.{_RULE_NAME}\.txt|"
    rf"(?:[-_]{_RULE_NAME})?(?:\.txt|\.php)?)/?",
    re.ASCII | re.IGNORECASE,
)


def recovery_url(source: str, location: str | None, *, expanded: bool = False) -> str | None:
    """Accept only the sampled apex and its www, never arbitrary sibling hosts."""
    start = _HTTPS.fullmatch(source)
    if not start or not location:
        return None
    host = start[1].lower()
    path = start[2] or "/"
    query = ""
    original = path
    if expanded:
        # Only syntax we can validate before normalizing. Never strip a query
        # to manufacture a different destination or retain an anchor identifier.
        if not location.isascii() or any(ord(c) <= 32 or c in "\\\x7f" for c in location):
            return None
        path, mark, previous = path.partition("?")
        if mark and not _LANGUAGE_QUERY.fullmatch(previous):
            return None
        location, mark, value = location.partition("#")[0].partition("?")
        if mark:
            if not _LANGUAGE_QUERY.fullmatch(value):
                return None
            query = "?" + value
            location = location or path
        if location.startswith("//"):
            location = "https:" + location
        elif relative := re.fullmatch(
            r"(?:\./)?((?:[a-zA-Z]|\.well-known/)[a-zA-Z0-9._/-]*)", location
        ):
            # Resolve a single current-directory prefix only. The entire resulting
            # path must still be an approved landing or same-origin rules alias.
            location = path.rpartition("/")[0] + "/" + relative[1]
    if location.startswith("/"):
        target, dest = host, location
    elif match := _HTTPS.fullmatch(location) or _DEFAULT_PORT.fullmatch(location):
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
    if (host, original) == (target, dest + query):
        return None
    if path == "/robots.txt" or (expanded and _RULES.fullmatch(path)):
        if query and host != target:
            return None  # Never reinterpret a parameterized policy on another authority.
        if dest != "/robots.txt" and not (expanded and host == target and _RULES.fullmatch(dest)):
            return None
    elif not all(
        p == "/" or _HOME.fullmatch(p) or (expanded and _PUBLIC.fullmatch(p)) for p in (path, dest)
    ):
        return None
    return f"https://{target}{dest}{query}"


def redirect_reason(source: str, locations: list[str]) -> str:
    """Explain a rejected hop without storing arbitrary paths, identifiers or queries."""
    if len(locations) != 1:
        return "multiple_locations" if locations else "missing_location"
    value = locations[0]
    if not value or not value.isascii() or any(ord(c) <= 32 or c in "\\\x7f" for c in value):
        return "invalid_location"
    try:
        dest = urlsplit(value)
        start = urlsplit(source)
        if dest.scheme and dest.scheme.lower() != "https":
            return "non_https"
        if dest.netloc:
            if not dest.hostname or dest.netloc.lower() not in {
                dest.hostname,
                dest.hostname + ":443",
            }:
                return "noncanonical_authority"
            domain = registrable_domain(start.hostname or "")
            if registrable_domain(dest.hostname) != domain:
                return "different_site"
            if dest.hostname not in {domain, "www." + domain}:
                return "other_subdomain"
        # Classify explicit account/verification paths even when the destination
        # also contains a return URL. Never save that URL or follow the redirect.
        if re.search(r"(?:^|/)(?:log-?in|sign-?in|auth|account|sso)(?:/|$)", dest.path, re.I):
            return "account_path"
        if re.search(r"(?:^|/)(?:captcha|challenge|verify|age-?check)(?:/|$)", dest.path, re.I):
            return "verification_path"
        if "?" in value or "#" in value:
            return "query_or_fragment"
        if (dest.hostname or start.hostname) == start.hostname and (dest.path or "/") == start.path:
            return "self_redirect"
        if _RULES.fullmatch(start.path) and dest.path != start.path:
            if dest.path in {"", "/"} or _HOME.fullmatch(dest.path) or _PUBLIC.fullmatch(dest.path):
                return "rules_to_page"
            return "alternate_rules_path"
    except ValueError:
        return "invalid_location"
    return "unapproved_path_or_form"
