"""Classify a DNS namespace offline, not a site's owner, audience or hosting location."""

import json
from importlib.metadata import version
from importlib.resources import files

from web_openness.domains import _EXTRACT, canonical_hostname

_DATA = json.loads((files("web_openness") / "data/domain-geography.json").read_bytes())
_TYPES = {name: kind for kind, names in _DATA["other"].items() for name in names}
_SOURCE = (
    f"iana-root:{_DATA['registry_date']};iana-regions:{_DATA['regions_date']};"
    f"tldextract:{version('tldextract')}"
)


def domain_geography(host: str) -> dict[str, str | None]:
    """Return registry and private suffixes, plus the active TLD's IANA association.

    UK maps to GB. AC, EU and SU are exceptional or historical namespaces, not
    current ISO 3166-1 assignments. A private suffix is a tenant boundary only.
    """
    name = canonical_hostname(host)
    parts = _EXTRACT(name)
    if not parts.registry_suffix or "." not in name:
        raise ValueError("expected a host with a recognized public suffix")
    tld = name.rsplit(".", 1)[-1]
    code = _DATA["aliases"].get(tld, tld.upper())
    region = _DATA["regions"].get(code)
    country = region is not None and code not in {"AC", "EU", "SU"}
    return {
        "tld": tld,
        "public_suffix": parts.registry_suffix,
        "private_suffix": parts.suffix if parts.is_private else None,
        "tld_type": "country-code" if region else _TYPES.get(tld, "unknown"),
        "namespace_code": code if region else None,
        "namespace_name": region,
        "country_code": code if country else None,
        "country_name": region if country else None,
        "source": _SOURCE,
    }
