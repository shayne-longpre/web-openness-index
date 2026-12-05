"""Look up reviewed first-party offers without requesting a page or inferring a paywall."""

import argparse
import json
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

REFERENCES = Path(__file__).resolve().parents[1] / "validation/publisher-offers.json"


def lookup(references: dict, url: str) -> dict:
    target = urlsplit(url)
    if target.scheme not in {"http", "https"} or not target.hostname or target.username is not None:
        raise ValueError("use an HTTP(S) URL without credentials")
    # No transfer to subdomains, ports, rewritten paths, or another query variant.
    record = references.get(target.netloc.lower())
    prefix = record.get("path_prefix") if record else None
    if not record or (
        prefix and target.path != prefix and not target.path.startswith(prefix + "/")
    ):
        return {"publisher": None, "work": None}
    return {
        "publisher": {k: v for k, v in record.items() if k != "works"},
        "work": record.get("works", {}).get(urldefrag(url).url),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("url")
    print(json.dumps(lookup(json.loads(REFERENCES.read_bytes()), cli.parse_args().url), indent=2))
