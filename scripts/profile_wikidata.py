"""Exact official websites and explicit Wikidata types. Never visit listed websites."""

import argparse
import json
import re
import time
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from web_openness.config import DEFAULT_USER_AGENT
from web_openness.domains import canonical_hostname, registrable_domain

if __package__:
    from .wikidata_labels import ENDPOINT
else:
    from wikidata_labels import ENDPOINT

DATA = Path(__file__).resolve().parents[1] / "data"
PANEL = DATA / "validation/crux-indicators/profiles.jsonl"
FILE = "crux-wikidata-types.jsonl"
QID = re.compile(r"Q[1-9][0-9]*")
ENTITY = "http://www.wikidata.org/entity/"

# Exact P31 identifiers, not words in names, descriptions or domain names.
# A store, social network or newspaper can specialize in any subject.
CLASSES = {
    "Q2001305": ("media", None),  # television channel
    "Q1616075": ("media", None),  # television station
    "Q1254874": ("media", None),  # television network
    "Q5009242": ("media", None),  # cable channel
    "Q559856": ("media", None),  # online video platform
    "Q59152282": ("media", None),  # video streaming service
    "Q28933155": ("media", "news"),  # news aggregation website
    "Q11313190": ("publisher", "sports"),  # sports newspaper
    "Q1110794": ("publisher", None),  # daily newspaper
    "Q17232649": ("publisher", "news"),  # news website
    "Q72398691": ("publisher", "games"),  # video game news website
    "Q9397629": ("publisher", "lifestyle"),  # fashion magazine
    "Q22575733": ("publisher", "entertainment"),  # TV magazine
    "Q1002697": ("publisher", None),  # periodical
    "Q41298": ("publisher", None),  # magazine
    "Q24634210": ("media", None),  # podcast show
    "Q7094076": ("reference", None),  # online database
    "Q130735522": ("reference", "entertainment"),  # online film database
    "Q1414426": ("reference", "entertainment"),  # film database
    "Q29043181": ("reference", "sports"),  # sports database
    "Q55341040": ("reference", "games"),  # video game database
    "Q86470233": ("reference", "entertainment"),  # anime and manga database
    "Q212805": ("reference", None),  # digital library
    "Q7397": ("software", None),  # software
    "Q341": ("software", None),  # free software
    "Q166142": ("software", None),  # application software
    "Q40056": ("software", None),  # computer program
    "Q9135": ("software", "technology"),  # operating system
    "Q131212": ("software", "technology"),  # text editor
    "Q856108": ("software", "religion"),  # Biblical software
    "Q874411": ("software", None),  # browser extension
    "Q1373429": ("software", None),  # video editing software
    "Q115203600": ("hosting", "technology"),  # repository hosting service
    "Q1343205": ("hosting", None),  # file hosting
    "Q2721136": ("hosting", None),  # image hosting
    "Q1334294": (None, "technology"),  # software repository
    "Q133284163": ("software", "technology"),  # generative AI chatbot
    "Q870780": ("software", "technology"),  # chatbot
    "Q4182287": ("search", None),  # search engine
    "Q6078050": ("education", "education"),  # education platform
    "Q163740": ("nonprofit", None),  # nonprofit organization
    "Q168210": ("forum", None),  # Internet forum
    "Q3220391": ("social", None),  # social networking service
    "Q612825": ("social", "social"),  # online dating service
    "Q3963243": ("social", "news"),  # social news website
    "Q133797182": (None, "arts"),  # art-sharing website
    "Q111429877": (None, "arts"),  # fiction repository
    "Q3814081": ("marketplace", None),  # app marketplace
    "Q16001076": ("marketplace", None),  # 3D printing marketplace
    "Q2221810": ("commerce", "health"),  # medical equipment shop
    "Q4382945": ("commerce", None),  # online shop
    "Q27970162": ("commerce", None),  # hardware store chain
    "Q76213285": ("commerce", None),  # clothing store chain
    "Q3390477": ("marketplace", None),  # online marketplace
    "Q507619": ("commerce", None),  # retail chain
    "Q2549179": ("commerce", None),  # department store chain
    "Q2127330": ("travel", "travel"),  # public transport company
    "Q4438121": (None, "sports"),  # sports organization
    "Q2485448": (None, "sports"),  # sports governing body
    "Q39835986": (None, "sports"),  # sports website
    "Q786820": ("business", "automotive"),  # automobile manufacturer
    "Q130500293": ("games", "games"),  # browser game website
    "Q39827535": ("games", "games"),  # online chess playing site
    "Q81989119": ("games", "games"),  # video game distribution platform
    "Q1137109": (None, "games"),  # video game publisher
    "Q7889": (None, "games"),  # video game
    "Q770881": ("gambling", "gambling"),  # online casino
    "Q664702": ("gambling", "gambling"),  # bookmaker
    "Q11074464": ("adult", "adult"),  # pornography website
}
MEDIA = {"Q559856": "video", "Q59152282": "video", "Q2721136": "image"}


def pending(profiles):
    missing = []
    for row in profiles:
        if row["review"] == "opt_out":
            continue
        labels = row["labels"]
        if not labels["function"] or not labels["topic"]:
            host, domain = row["sample"], row["domain"]
            if canonical_hostname(host) != host or registrable_domain(host) != domain:
                raise ValueError("invalid profile host")
            missing.append((bool(labels["function"]), bool(labels["topic"]), host, domain))
    return [(h, d) for _, _, h, d in sorted(missing)]


def query(client, batch):
    variants = {
        f"{scheme}://{host}{end}"
        for sample, domain in batch
        for host in {sample, domain}
        for scheme in ("https", "http")
        for end in ("", "/")
    }
    urls = " ".join(f"<{url}>" for url in sorted(variants))
    sparql = f"""SELECT DISTINCT ?url ?item ?type ?label WHERE {{
      VALUES ?url {{ {urls} }}
      ?item wdt:P856 ?url ; wdt:P31 ?type .
      ?type rdfs:label ?label . FILTER(lang(?label)="en")
    }}"""
    response = client.get(ENDPOINT, params={"format": "json", "query": sparql})
    response.raise_for_status()
    facts = set()
    types = {}
    for row in response.json()["results"]["bindings"]:
        url = row["url"]["value"]
        item, kind = (row[k]["value"] for k in ("item", "type"))
        if url not in variants or not (item.startswith(ENTITY) and kind.startswith(ENTITY)):
            raise ValueError("unexpected Wikidata binding")
        item, kind = item.removeprefix(ENTITY), kind.removeprefix(ENTITY)
        if not (QID.fullmatch(item) and QID.fullmatch(kind)):
            raise ValueError("unexpected Wikidata identifier")
        facts.add((urlsplit(url).hostname, item, kind))
        types[kind] = row["label"]["value"]
    return {"facts": sorted(facts), "types": types}


def collect():
    profiles = [json.loads(row) for row in PANEL.read_text().splitlines()]
    targets = pending(profiles)
    if not 1 <= len(targets) <= 1000 or len({d for _, d in targets}) != len(targets):
        raise ValueError("expected a unique, bounded research panel")
    output = DATA / "catalogs" / FILE
    with httpx.Client(
        headers={"User-Agent": DEFAULT_USER_AGENT}, timeout=25, follow_redirects=False
    ) as client:
        for i, batch in enumerate(batched(targets, 18)):
            if i:
                time.sleep(5)
            elif output.exists():
                raise FileExistsError(output)
            try:
                result = query(client, batch)
            except httpx.HTTPError as error:
                status = (
                    error.response.status_code
                    if isinstance(error, httpx.HTTPStatusError)
                    else type(error).__name__
                )
                raise SystemExit(f"Wikidata stopped at batch {i + 1}: {status}") from None
            result.update(version=datetime.now(UTC).isoformat(), targets=batch)
            with output.open("a" if i else "x") as stream:
                stream.write(json.dumps(result, sort_keys=True) + "\n")
            print(f"{i + 1}: {len(batch)} domains, {len(result['facts'])} facts", flush=True)


def evidence_for(folder, targets):
    path = folder / FILE
    if not path.exists():
        return
    allowed = {
        h for t in targets if t.get("review_status") != "opt_out" for h in (t["host"], t["domain"])
    }
    for line in path.read_text().splitlines():
        row = json.loads(line)
        queried = {host for pair in row["targets"] for host in pair}
        if datetime.fromisoformat(row["version"]).tzinfo is None:
            raise ValueError("missing Wikidata timestamp offset")
        for host, item, kind in row["facts"]:
            if host not in queried or not (QID.fullmatch(item) and QID.fullmatch(kind)):
                raise ValueError("invalid cached Wikidata fact")
            if host in allowed and kind in CLASSES:
                function, topic = CLASSES[kind]
                yield dict(
                    host=host,
                    source="Wikidata",
                    version=row["version"],
                    basis="directory",
                    function=function,
                    topic=topic,
                    category=item,
                    instance_of=kind,
                    **({"modalities": [MEDIA[kind]]} if kind in MEDIA else {}),
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", required=True)
    parser.parse_args()
    collect()
