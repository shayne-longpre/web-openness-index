"""Source attribution in the different WARC metadata formats preserved by Dolma."""

import ipaddress
from collections.abc import Mapping
from urllib.parse import urlsplit

from web_openness.domains import canonical_hostname


def source_host(metadata: Mapping[str, object]) -> str:
    """Different Dolma inputs preserve different WARC URL fields; abstain on conflict."""
    hosts = set()
    for field in ("warc_url", "WARC-Target-URI", "url"):
        if not isinstance(raw := metadata.get(field), str):
            continue
        try:
            url = urlsplit(raw)
            if url.scheme in {"http", "https"} and url.hostname:
                hosts.add(canonical_hostname(url.hostname))
        except ValueError:
            continue
    if len(hosts) != 1:
        return ""
    host = hosts.pop()
    if host[-1].isdigit():
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            return ""  # Publish domain totals, not literal IP addresses.
    return host
