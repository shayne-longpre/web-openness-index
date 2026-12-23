"""Build the offline namespace snapshot from two local, unmodified IANA downloads.

Inputs (in order):
https://data.iana.org/TLD/v1/tlds.json
https://www.iana.org/assignments/language-subtag-registry/language-subtag-registry
"""

import argparse
import hashlib
import json
import re
from pathlib import Path


def build(tlds: bytes, regions: bytes) -> dict[str, object]:
    data = json.loads(tlds)
    if data["meta"]["specversion"] != 1:
        raise ValueError("unsupported IANA registry format")
    text = regions.decode().replace("\r\n", "\n")
    names = dict(re.findall(r"Type: region\nSubtag: ([A-Z]{2})\nDescription: ([^\n]+)", text))
    countries = {}
    aliases = {}
    other: dict[str, list[str]] = {}
    for row in data["domains"]:
        if row["status"] != "active":
            continue
        tld = row["name"]
        if row["type"] == "country-code":
            code = row.get("iso3166_code") or ("GB" if tld == "uk" else tld.upper())
            countries[code] = names[code]
            if tld != code.lower():
                aliases[tld] = code
        else:
            other.setdefault(row["type"], []).append(tld)
    if "GB" not in countries or "com" not in other.get("generic", []):
        raise ValueError("incomplete registry")
    return {
        "registry_date": data["meta"]["generated"][:10],
        "registry_sha256": hashlib.sha256(tlds).hexdigest(),
        "regions_date": text.splitlines()[0].removeprefix("File-Date: "),
        "regions_sha256": hashlib.sha256(regions).hexdigest(),
        "regions": countries,
        "aliases": aliases,
        "other": {k: sorted(values) for k, values in other.items()},
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tlds", type=Path)
    cli.add_argument("regions", type=Path)
    args = cli.parse_args()
    snapshot = build(args.tlds.read_bytes(), args.regions.read_bytes())
    output = Path(__file__).resolve().parents[1] / "src/web_openness/data/domain-geography.json"
    output.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
