"""Operator-reviewed library pins, independent of the HTML being measured."""

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from types import MappingProxyType
from urllib.parse import urlsplit

from web_openness.domains import canonical_hostname, registrable_domain

if __package__:
    from .pilot_browser import static_type
else:
    from pilot_browser import static_type


# Only versioned UI libraries seen in the pilot. An allowed path *also* needs
# an exact per-publisher pin, an HTML declaration and a browser request.
_LIBRARIES = {
    "cdnjs.cloudflare.com": re.compile(
        r"/ajax/libs/(?:jquery|twitter-bootstrap|micromodal|font-awesome)/\d+\.\d+\.\d+/"
    ),
    "cdn.jsdelivr.net": re.compile(r"/npm/(?:bootstrap|@popperjs/core|popper\.js)@\d+\.\d+\.\d+/"),
}


def _digest(pin):
    if isinstance(pin, str):
        if re.fullmatch("[0-9a-f]{64}", pin):
            return pin
        algorithm, _, encoded = pin.partition("-")
        if algorithm in {"sha256", "sha384", "sha512"}:
            raw = base64.b64decode(encoded, validate=True)
            if len(raw) == hashlib.new(algorithm).digest_size:
                return raw.hex()
    raise ValueError("expected SHA-256 hex or a single SHA-256/384/512 integrity pin")


def matches(pin, asset):
    """The common SHA-256 evidence hash was already checked against the body."""
    if len(pin) == 64:
        return pin == asset.evidence.content_sha256
    return pin == hashlib.new({96: "sha384", 128: "sha512"}[len(pin)], asset.body).hexdigest()


def _publisher(origin):
    # Never echo userinfo from an accidental paste into the review file.
    try:
        host = canonical_hostname(urlsplit(origin).hostname or "")
        if origin == "https://" + host:
            return registrable_domain(host)
    except ValueError:
        pass
    raise ValueError("expected exact HTTPS publisher origin")


@dataclass(frozen=True)
class ExternalAssets:
    pins: dict

    def __post_init__(self):
        if not isinstance(self.pins, dict) or not self.pins:
            raise ValueError("expected a nonempty map of publisher origins")
        checked = {}
        for origin, files in self.pins.items():
            if (
                not isinstance(origin, str)
                or not isinstance(files, dict)
                or not 1 <= len(files) <= 5
            ):
                raise ValueError("expected one to five pinned URLs per publisher")
            home = _publisher(origin)
            hosts = set()
            pins = {}
            for url, pin in files.items():
                if not isinstance(url, str):
                    raise ValueError("expected an exact asset URL")
                try:
                    dst = urlsplit(url)
                except ValueError:
                    raise ValueError("invalid library URL") from None
                hosts.add(dst.netloc)
                if (
                    len(hosts) != 1
                    or dst.netloc not in _LIBRARIES
                    or not _LIBRARIES[dst.netloc].match(dst.path)
                    or not static_type(url)
                    or home == registrable_domain(dst.netloc)
                ):
                    raise ValueError("expected versioned UI files on one external library origin")
                pins[url] = _digest(pin)
            checked[origin] = MappingProxyType(pins)
        object.__setattr__(self, "pins", MappingProxyType(checked))

    def for_page(self, url):
        page = urlsplit(url)
        return self.pins.get(f"{page.scheme}://{page.netloc}", {})


def load(path):
    def unique(items):
        mapping = dict(items)
        if len(mapping) != len(items):
            raise ValueError("duplicate origin or asset in review manifest")
        return mapping

    return ExternalAssets(json.loads(path.read_bytes(), object_pairs_hook=unique))
