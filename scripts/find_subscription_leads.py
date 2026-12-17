"""Read WDC embedded-JSON-LD N-Quads on stdin. Emit leads, never labels or requests.

    gzip -dc saved-quads.nq.gz | python scripts/find_subscription_leads.py

WDC blank-node identifiers are local to one source page. A subscription on a
watch action or related work is not evidence about the page's primary work.
Verify the original HTML and consult the operator before labeling a candidate.
"""

import argparse
import json
import sys
from collections.abc import Iterable, Iterator
from itertools import groupby, islice
from urllib.parse import urlsplit

from web_openness.work_declarations import WORK_TYPES

RDF_TYPE = "<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>"
TRUE = {
    '"true"',
    '"true"^^<http://www.w3.org/2001/XMLSchema#boolean>',
    "<http://schema.org/True>",
    "<https://schema.org/True>",
    '"http://schema.org/True"',
    '"https://schema.org/True"',
}


def schema(term: str) -> str:
    for base in ("<http://schema.org/", "<https://schema.org/"):
        if term.startswith(base) and term.endswith(">"):
            return term[len(base) : -1]
    return ""


def quads(lines: Iterable[str]) -> Iterator[tuple[str, str, str, str]]:
    for line in lines:
        tail = line.rsplit(None, 2)
        if len(tail) != 3 or tail[2] != "." or not tail[1].startswith("<"):
            continue
        triple = tail[0].split(None, 2)
        if len(triple) == 3 and tail[1].endswith(">"):
            yield tail[1][1:-1], triple[0], triple[1], triple[2]


def find(lines: Iterable[str], limit: int = 20) -> Iterator[dict[str, str]]:
    hosts: set[str] = set()
    for page, rows in groupby(quads(lines), key=lambda quad: quad[0]):
        try:
            parsed = urlsplit(page)
            if parsed.scheme not in {"https", "http"} or not parsed.hostname:
                continue
            if parsed.query or parsed.fragment or parsed.username or parsed.password:
                continue
            host = parsed.hostname
        except ValueError:
            continue
        if host in hosts:
            continue
        types: dict[str, str] = {}
        declarations: list[tuple[str, str]] = []
        for _, subject, predicate, obj in islice(rows, 10_000):
            if predicate == RDF_TYPE and schema(obj):
                types[subject] = schema(obj)
            elif schema(predicate) == "requiresSubscription":
                declarations.append((subject, obj))
        if next(rows, None) is not None:  # incomplete page graph
            continue
        for subject, obj in declarations:
            typ = types.get(subject, "")
            if typ not in WORK_TYPES or typ in {"WebPage", "WebSite"}:
                continue
            if obj not in TRUE and types.get(obj) != "MediaSubscription":
                continue
            hosts.add(host)
            yield {"url": page, "work_type": typ, "declaration": "true" if obj in TRUE else "plan"}
            break
        if len(hosts) >= limit:
            return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=20, help="maximum distinct hosts to print")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("limit must be positive")
    for candidate in find(sys.stdin, args.limit):
        print(json.dumps(candidate), flush=True)
