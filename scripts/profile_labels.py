"""Offline domain context. Directory estimates are not observations of page content."""

import csv
import gzip
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import get_args

from web_openness.domain_labels import AGREEMENT, TOPICS, load_labels
from web_openness.domains import registrable_domain
from web_openness.site_catalog import digest

if __package__:
    from .profile_wikidata import evidence_for
    from .study import domain_topics
else:
    from profile_wikidata import evidence_for
    from study import domain_topics

ROOT = Path(__file__).resolve().parents[1]
CATALOGS = ROOT / "data/catalogs"
REVIEWS = ROOT / "validation/wave-1-labels.jsonl"
BEAR_SHA = "5bd8d8bee2a47d4d5af10ba845c91c6ebc05de76e2d5d8739762a8a8aafb4d0d"
HIPO_SHA = "c55ba8934bda8205ea6ad34f60e6620e4968f1da5c20eebdba8561807c544ff8"
LEVELS = ("reviewed", "directory", "historical")

# Use the existing review vocabulary. A subject alone (e.g. sports) says nothing
# about whether the site sells goods, publishes articles or runs a forum.
CLASSES = {name: next(iter(pairs)) for name, pairs in AGREEMENT.items() if len(pairs) == 1}
CLASSES.update(
    {
        "News & Media": ("media", "news"),
        "Shopping": ("commerce", "shopping"),
        "Forums & Communities": ("forum", "social"),
        "Communication": ("communication", None),
        "Tools & Utilities": ("software", None),
        "Non-Profit": ("nonprofit", None),
    }
)
SUBJECTS = {
    "AI & Machine Learning": "technology",
    "Web Development": "technology",
    "Cybersecurity": "technology",
    "Legal": "law",
    "Books & Literature": "arts",
    "Arts & Culture": "arts",
    "Photography": "arts",
    "Food & Drink": "food",
    "Home & Garden": "home",
    "Fashion & Beauty": "lifestyle",
    "Investing": "finance",
    "Cryptocurrency": "finance",
    "Gaming": "games",
    "Computers": "technology",
}
SERVICES = {
    "periodical": "publisher",
    "commerce": "commerce",
    "company_website": "business",
    "social_media": "social",
    "reference_database": "reference",
    "government": "government",
    "scholarly_publishing": "publisher",
    "research_repository": "research",
}
HISTORICAL_TOPICS = {
    "academic": "science",
    "biomedical_health": "health",
    "cultural_artistic": "arts",
    "e_commerce": "shopping",
    "education_knowledge": "education",
    "government_policy": "government",
    "legal": "law",
    "technology_code": "technology",
    "computers": "technology",
}
TOPIC_NAMES = set(get_args(TOPICS)) - {"general", "adult", "gambling"}
# Each of these is an explicit descriptor of a service, not a product or subject.
ROLE_TAGS = {
    "commerce": {"online shopping", "online store", "retail", "e-commerce", "ecommerce"},
    "marketplace": {"online marketplace", "marketplace", "classifieds", "buy and sell"},
    "forum": {"forums", "discussion forum", "discussion forums"},
    "publisher": {"newspaper", "journalism", "local news", "sports news"},
    "education": {"university", "online learning", "online courses"},
    "games": {"online games", "gaming platform", "free games"},
    "software": {"web application", "online tools", "software as a service"},
    "media": {"video sharing", "streaming service", "video streaming", "music streaming"},
    "reference": {"digital library", "online library", "business directory"},
    "search": {"search engine"},
}
FORMAT_TAGS = {
    "video": {"video", "videos", "video sharing", "video streaming", "video conferencing"},
    "audio": {"audio", "podcasts"},
    "image": {"images", "photos", "photo sharing"},
    "text": {"ebooks", "free ebooks", "articles", "short stories", "electronic books"},
}
FORMAT_CLASSES = {"Video & Streaming": "video", "Music & Audio": "audio", "Photography": "image"}
EVIDENCE_TAGS = {"auctions", "shopping"}.union(*ROLE_TAGS.values(), *FORMAT_TAGS.values())


def _directory(category, tags=frozenset()):
    """Map controlled classes, not URL words, flags or arbitrary description text."""
    topic = SUBJECTS.get(category, category.lower())
    if topic in {"adult", "gambling"}:
        return None, None
    function, topic = CLASSES.get(category, (None, topic if topic in TOPIC_NAMES else None))
    if category == "Gaming" and tags & {
        "betting",
        "lottery",
        "gambling",
        "sports betting",
        "casino",
    }:
        return None, None  # gaming and gambling are not interchangeable
    roles = {role for role, terms in ROLE_TAGS.items() if terms & tags}
    if category == "Shopping" and ("marketplace" in roles or "auctions" in tags):
        function = "marketplace"
    elif category == "News & Media" and "publisher" in roles:
        function = "publisher"
    elif not function and len(roles) == 1:
        function = roles.pop()
    elif category == "Fashion & Beauty" and "shopping" in tags and not roles:
        function = "commerce"
    return function, topic


def _directories(folder, domains, add):
    path = folder / "dirbear-202609.csv.gz"
    if path.exists():
        if digest(path) != BEAR_SHA:
            raise ValueError("unexpected Dir Bear September 2026 archive")
        with gzip.open(path, "rt", encoding="utf-8", newline="") as lines:
            for row in csv.DictReader(lines):
                host = row["domain"]
                if host not in domains:
                    continue
                category = row["category"]
                tags = set(row["tags"].split("|"))
                function, topic = _directory(category, tags)
                formats = {kind for kind, terms in FORMAT_TAGS.items() if tags & terms}
                if category in FORMAT_CLASSES:
                    formats.add(FORMAT_CLASSES[category])
                add(
                    host,
                    "Dir Bear",
                    row["build"],
                    "directory",
                    function,
                    topic,
                    category=category,
                    tags=sorted(tags & EVIDENCE_TAGS),
                    modalities=sorted(formats),
                )
    path = folder / "university-directory.json"
    if path.exists():
        if digest(path) != HIPO_SHA:
            raise ValueError("unexpected Hipo university directory")
        for school in json.loads(path.read_bytes()):
            for host in domains.intersection(school["domains"]):
                add(
                    host,
                    "Hipo",
                    "90b1067126ef2726fb087b965dae5991a5a9777b",
                    "directory",
                    "education",
                    "education",
                    category=school["name"],
                )


def _catalog(folder, domains, by_host, add):
    path = folder / "curlie-v1.tar.gz"
    if path.exists():
        for domain, categories in domain_topics(path, domains).items():
            for name in categories:
                topic = HISTORICAL_TOPICS.get(name, name)
                if topic in TOPIC_NAMES:
                    add(domain, "Curlie", "v1", "historical", None, topic, category=name)
    path = folder / "research-index.sqlite"
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("""
            SELECT host, facet, value, source, fingerprint, locator
            FROM label JOIN source ON source.id = label.source
            WHERE source = 'labels' OR source LIKE 'operator:%'
            ORDER BY host, source, facet, value
        """)
        for host, facet, value, source, version, locator in rows:
            if host not in by_host or facet not in {"service", "topic", "operator"}:
                continue
            function = SERVICES.get(value) if facet == "service" else None
            if facet == "operator" and value in {"government", "nonprofit"}:
                function = value
            topic = HISTORICAL_TOPICS.get(value, value) if facet == "topic" else None
            reviewed = source.startswith("operator:")
            add(
                host,
                "Operator review" if reviewed else "DPI",
                locator if reviewed else version,
                "reviewed" if reviewed else "historical",
                function,
                topic if topic in TOPIC_NAMES else None,
                category=value,
            )


def _resolve(evidence):
    row = {
        "evidence": evidence,
        "modalities": sorted({m for e in evidence for m in e.get("modalities", [])}),
    }
    for facet in ("function", "topic"):
        # A weaker source can't overrule a review, but the discrepancy is still useful.
        row[facet + "_disagreement"] = len({e[facet] for e in evidence if e.get(facet)}) > 1
        row[facet], row[facet + "_basis"] = None, "unknown"
        for level in LEVELS:
            values = {e[facet] for e in evidence if e["basis"] == level and e.get(facet)}
            if values:
                if len(values) == 1:
                    row[facet], row[facet + "_basis"] = values.pop(), level
                else:
                    row[facet + "_basis"] = "conflict"
                break  # A weaker source cannot break a tie.
    bases = {row["function_basis"], row["topic_basis"]}
    if "conflict" in bases:
        row["status"] = "conflict"
    elif "unknown" in bases:
        row["status"] = "partial" if len(bases) > 1 or row["modalities"] else "unknown"
    else:
        row["status"] = max(bases, key=LEVELS.index)
    return row


def labels_for(targets, radar=None, *, catalogs=CATALOGS, reviewed=REVIEWS):
    """Join domain directories at the apex, host annotations at the sampled host only."""
    by_host = {t["host"]: t["domain"] for t in targets}
    domains = set(by_host.values())
    if len(domains) != len(targets) or any(registrable_domain(h) != d for h, d in by_host.items()):
        raise ValueError("expected one target per domain")
    evidence = defaultdict(list)

    def add(host, source, version, basis, function, topic, **extra):
        if function or topic or source == "Dir Bear":
            evidence[by_host.get(host, host)].append(
                dict(
                    host=host,
                    source=source,
                    version=version,
                    basis=basis,
                    function=function,
                    topic=topic,
                    **extra,
                )
            )

    if reviewed.exists():
        version = digest(reviewed)
        for host, label in load_labels(reviewed).items():
            if host in by_host and "reviewed_function" in label.facets():
                add(
                    host,
                    "Wave 1 review",
                    version,
                    "reviewed",
                    label.function,
                    label.topic,
                    category=label.status,
                    reference=str(label.reference) if label.reference else None,
                )
    _directories(catalogs, domains, add)
    _catalog(catalogs, domains, by_host, add)
    for row in evidence_for(catalogs, targets):
        add(**row)
    for host, record in (radar or {}).items():
        if host not in domains and host not in by_host:
            continue
        for category in record["categories"]:
            name = category if isinstance(category, str) else category["name"]
            add(
                host,
                "Cloudflare Radar",
                record["observed_at"],
                "directory",
                *_directory(name),
                category=name,
            )
    return {t["domain"]: _resolve(evidence[t["domain"]]) for t in targets}
