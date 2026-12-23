"""Classify a captured homepage, not its links, named entities or nested products."""

import re
from typing import TypedDict

from web_openness.domain_labels import FUNCTIONS, TOPICS
from web_openness.probes.metadata import MetadataHTMLParser
from web_openness.static_html import parse_static_html
from web_openness.work_declarations import _document, _schema_context

Pair = tuple[FUNCTIONS | None, TOPICS | None]

# A specialist newspaper or store need not cover general news or shopping.
_TYPES: dict[str, Pair] = {
    "NewsMediaOrganization": ("publisher", None),
    "CollegeOrUniversity": ("education", "education"),
    "EducationalOrganization": ("education", "education"),
    "School": ("education", "education"),
    "GovernmentOrganization": ("government", None),
    "ResearchOrganization": ("research", None),
    "MedicalOrganization": (None, "health"),
    "Hospital": (None, "health"),
    "BankOrCreditUnion": ("finance", "finance"),
    "InsuranceAgency": ("finance", "finance"),
    "FinancialService": ("finance", "finance"),
    "OnlineStore": ("commerce", None),
    "Store": ("commerce", None),
    "Hotel": ("travel", "travel"),
    "TravelAgency": ("travel", "travel"),
    "TelevisionStation": ("media", None),
    "RadioStation": ("media", None),
    "SoftwareApplication": ("software", None),
    "WebApplication": ("software", None),
}

# Only bounded title/description fields count. A generic word like "technology",
# "news" or "shop" is insufficient; the site's language is not a topic.
_PHRASES: dict[str, tuple[Pair, str]] = {
    "news": (
        ("publisher", "news"),
        r"breaking news|latest news|world news|daily newspaper|últimas noticias|"
        r"últimas notícias|actualités en direct|aktuelle nachrichten|последние новости",
    ),
    "tech_news": (("publisher", "technology"), r"tech(?:nology)? news|noticias de tecnología"),
    "sports_news": (
        ("publisher", "sports"),
        r"sports news|noticias deportivas|notícias esportivas",
    ),
    "health_news": (("publisher", "health"), r"health news|medical news"),
    "science_news": (("publisher", "science"), r"science news|scientific news"),
    "business_news": (("publisher", "business"), r"business news|noticias de negocios"),
    "games_news": (("publisher", "games"), r"video game news|gaming news"),
    "education": (
        ("education", "education"),
        r"online courses|online learning platform|universidad de|universidade de|"
        r"université de|university of|higher education institution",
    ),
    "government": (
        ("government", "government"),
        r"official government portal|official government website|portal oficial del gobierno",
    ),
    "retail": (
        ("commerce", "shopping"),
        r"online shopping|online store|tienda en línea|loja virtual|boutique en ligne|"
        r"online-shop|интернет-магазин",
    ),
    "marketplace": (("marketplace", "shopping"), r"online marketplace|buy and sell online"),
    "finance": (("finance", "finance"), r"personal banking|online banking|banca en línea"),
    "hosting": (
        ("hosting", "technology"),
        r"web hosting|cloud hosting|hébergement web|alojamiento web|hospedagem de sites",
    ),
    "advertising": (
        ("advertising", "business"),
        r"advertising platform|ad exchange|programmatic advertising|demand[ -]side platform",
    ),
    "software": (
        ("software", "technology"),
        r"developer platform|software development tools|cloud infrastructure management",
    ),
    "business_software": (
        ("software", "business"),
        r"crm software|business management software|marketing automation platform|"
        r"crm (?:&|and|\+) marketing automation(?: platform| suite| software| for businesses|"
        r" for small business(?:es)?)",
    ),
    "sports_games": (
        ("games", "sports"),
        r"play (?:free )?(?:online )?(?:football|soccer|basketball|baseball|tennis|"
        r"cricket|hockey|golf|sports) (?:games|quizzes)",
    ),
    "games": (("games", "games"), r"play free games|free online games|juegos gratis online"),
    "forum": (("forum", None), r"discussion forum|foro de discusión|forum de discussion"),
    "search": (("search", "general"), r"web search engine|search the web"),
}
_SKIP = re.compile(
    r"\b(?:domain (?:is )?for sale|buy this domain|domain parked|access denied|"
    r"just a moment|verify you are human|service unavailable|under construction|"
    r"site not found|page not found|default web site page|not (?:a|an))\b"
)


class HomepageEvidence(TypedDict):
    status: str
    function: FUNCTIONS | None
    topic: TOPICS | None
    signals: list[str]


class _Metadata(MetadataHTMLParser):
    """Use the scanner's inert-markup handling and JSON-LD document limits."""

    def __init__(self) -> None:
        super().__init__()
        self.in_head = True
        self.fields: set[tuple[str, str]] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        super().handle_starttag(tag, attrs)
        if self._inert or not self.in_head:
            return
        if tag == "body":
            self.in_head = False
        elif tag == "meta":
            values = {k: v or "" for k, v in reversed(attrs)}
            name = (values.get("property") or values.get("name", "")).strip().lower()
            if name in {"description", "og:description", "og:title"}:
                self.fields.add((name.removeprefix("og:"), values.get("content", "")[:4096]))

    def handle_endtag(self, tag: str) -> None:
        super().handle_endtag(tag)
        if self.in_head and not self._inert:
            if tag == "head":
                self.in_head = False
            elif tag == "title" and self.title:
                self.fields.add(("title", self.title))


def _declarations(documents: list[str], host: str) -> dict[str, Pair]:
    roots = {f"{scheme}://{host}{slash}" for scheme in ("http", "https") for slash in ("", "/")}
    matches = {}
    for raw in documents:
        try:
            payload = _document(raw)
        except (ValueError, RecursionError):
            continue
        for obj in payload if isinstance(payload, list) else [payload]:
            if not isinstance(obj, dict) or not _schema_context(obj):
                continue
            graph = obj.get("@graph")
            for node in [obj, *graph] if isinstance(graph, list) else [obj]:
                if not isinstance(node, dict) or not _schema_context(node):
                    continue
                if "@context" not in node and "@context" not in obj:
                    continue
                url, identifier = node.get("url"), node.get("@id", "")
                if not isinstance(url, str) or url not in roots:
                    continue
                if not isinstance(identifier, str) or identifier.partition("#")[0] not in {
                    "",
                    *roots,
                }:
                    continue
                types = node.get("@type")
                for item in types if isinstance(types, list) else [types]:
                    if isinstance(item, str):
                        name = re.sub(r"^https?://schema\.org/", "", item)
                        if name in _TYPES:
                            matches["jsonld:" + name] = _TYPES[name]
    return matches


def homepage_evidence(html: str | None, host: str) -> HomepageEvidence | None:
    """Pass only a complete, unchallenged 200 HTML root. Never return source text."""
    if not html or len(html) > 1_500_000 or "\ufffd" in html:
        return None
    parser = _Metadata()
    if not parse_static_html(parser, html) or len(parser.fields) > 16:
        return None
    matches = _declarations(parser.json_ld_documents, host)
    declared = any(f and t for f, t in matches.values())
    phrases: dict[str, set[str]] = {"title": set(), "description": set()}
    # A reviewer, broadcaster or comparison site can name the same products.
    metadata = " ".join(value.casefold() for _, value in parser.fields)
    editorial = re.search(
        r"\b(?:news|reviews?|comparisons?|compare|scores|highlights|watch|odds)\b", metadata
    )
    interactive = re.search(r"\b(?:online|browser|trivia|quizzes|arcade)\b", metadata)
    for field, text in parser.fields:
        value = " ".join(text.casefold().split())
        if _SKIP.search(value):
            return None
        names = {
            name
            for name, (_, pattern) in _PHRASES.items()
            if re.search(rf"\b(?:{pattern})\b", value)
        }
        if any(name.endswith("_news") for name in names):
            names.discard("news")
        if editorial:
            names.difference_update({"sports_games", "games", "business_software"})
        elif not interactive:
            names.discard("sports_games")
        for name in names:
            matches[field + ":" + name] = _PHRASES[name][0]
        if any(all(_PHRASES[name][0]) for name in names):
            phrases[field].add(re.sub(r"[\W_]+", " ", value).strip())
    if not matches:
        return None
    functions = {f for f, _ in matches.values() if f}
    topics = {t for _, t in matches.values() if t}
    # A review outlet can advertise "latest news" without covering general news.
    if topics == {"news"} and re.search(r"\breviews\b", metadata):
        topics.clear()
        matches["metadata:reviews"] = ("publisher", None)
    typed_software = "title:business_software" in matches and matches.keys() & {
        "jsonld:SoftwareApplication",
        "jsonld:WebApplication",
    }
    status = "hint"
    if len(functions) > 1 or len(topics) > 1:
        status = "conflict"
    elif declared:
        status = "declared"
    elif typed_software or (
        functions
        and topics
        and phrases["title"]
        and any(
            all(title not in desc and desc not in title for title in phrases["title"])
            for desc in phrases["description"]
        )
    ):
        status = "corroborated"
    return {
        "status": status,
        "function": next(iter(functions)) if len(functions) == 1 else None,
        "topic": next(iter(topics)) if len(topics) == 1 else None,
        "signals": sorted(matches),
    }
