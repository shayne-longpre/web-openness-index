"""Experimental, offline reader of explicit English visitor restrictions, not a site verdict."""

import hashlib
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urlsplit

from web_openness.domains import registrable_domain
from web_openness.probes.policy_clauses import _EXCLUDED, _INLINE, _VOID

Field = Literal["ai", "scraping"]


@dataclass(frozen=True)
class Finding:
    field: Field
    actor: str
    activity: str
    material: str
    condition: str | None
    passage: str  # Private audit text. Only its hash and offsets go into public reports.

    @property
    def witness(self) -> str:
        return hashlib.sha256(self.passage.encode()).hexdigest()


@dataclass(frozen=True)
class Block:
    text: str
    lead: str = ""
    material_definition: str = ""


_HEADING = re.compile(
    r"(?:what is prohibited|prohibited (?:uses|activities)|"
    r"you agree not to do any of the following|"
    r"(?:in particular,? )?(?:you agree that,? )?you (?:may|must|shall) not):?",
    re.I,
)
_DEFINITION = re.compile(
    r"\bMaterial\b[^.;:]{0,70}\bfrom (?:or through using )?(?:this|our|the) website\b"
)
_LIST_VERB = re.compile(
    r"^(?:post|use|utili[sz]e|copy|access|collect|scrape|crawl|train|develop)\b", re.I
)
_BULLET = re.compile(r"^\s*(?:[-*•]|\(?[a-z0-9]{1,3}[.)])\s+", re.I)
_DIRECT = re.compile(
    r"^(?:(?:furthermore|in addition),? )?"
    r"(?:(?P<address>you|visitors?|users?) (?:agree (?:that you )?)?"
    r"(?:may not|must not|shall not|will not|not to)|"
    r"no (?P<universal>(?:entity|individual|person|organization)"
    r"(?: or (?:entity|individual|person|organization))?) may)\b",
    re.I,
)
_PASSIVE = re.compile(r"^the use of\b.{1,350}?\bis (?:strictly |expressly )?prohibited\b", re.I)
_SUMMARY = re.compile(r"^(?:AI )?training: not licen[cs]ed,? (?:with one exception:|except) ", re.I)
_MATERIAL = re.compile(
    r"\b(?:(?:content, data, or materials?|data|materials?) from the (?:services?|sites?)|"
    r"(?:our|the|this|its) (?:web ?pages?|sites?|websites?|services?|"
    r"content|materials?|source code|data|articles?))\b",
    re.I,
)
_BRAND = re.compile(r"\bdata from ([A-Z][a-z]+(?: [A-Z][a-z]+){0,2})\b")
_TRAIN = re.compile(r"\b(?:train(?:ing)?|fine[- ]tun(?:e|ing)|develop(?:ing|ment)?)\b", re.I)
_MODEL_BRIDGE = re.compile(
    r"(?:[ ,\-]|\b(?:and|or|the|of|an?|any|otherwise|training|train|developing|refining|"
    r"testing|develop|improve[d]?|have|trained|model|software|algorithm|supporting|operation|"
    r"fine|tuning|grounding)\b)*",
    re.I,
)
_MODEL = re.compile(
    r"\b(?:artificial intelligence|machine learning|AI|large language model)\b", re.I
)
_COLLECT = re.compile(
    r"\b(?:scrap(?:e|ing)|crawl(?:ing)?|bulk download(?:ing)?|systematically collect)\b", re.I
)
_CONDITION = re.compile(
    r"\b(?:without (?!limitation\b)[^.;]{0,90}?\b(?:consent|permission|licen[cs]e|approval)"
    r"|(?:except (?:for |as )?|with one exception: ?|unless |at a rate exceeding |"
    r"for the purpose of (?:creating|supplementing) )[^.;]{1,170})",
    re.I,
)
_UNCLEAR = re.compile(
    r"\b(?:for example|hypothetical|your own|third[- ]party (?:content|materials?)|"
    r"other (?:sites?|publishers?)|"
    r"you may (?!not\b)|not prohibited|not required|"
    r"(?:employees?|staff|editors?|authors?|researchers?) (?:may|must|shall)|"
    r"(?:ask|require|instruct|encourage|discuss|teach|prevent|stop)\b.{0,24}"
    r"\b(?:to|from)|(?:fail|refuse) to|not (?:only|prevent)|unless and until)\b",
    re.I,
)


def _article(sentence: str, host: str) -> str | None:
    if m := _MATERIAL.search(sentence):
        return m[0]
    if (m := _BRAND.search(sentence)) and host == m[1].replace(" ", "").lower():
        return m[0]
    return None


def _read(block: Block, following: str, host: str) -> list[Finding]:
    found: list[Finding] = []
    for sentence in re.split(r"(?<=[.!?;])\s+", block.text):
        sentence = _BULLET.sub("", sentence).strip()
        if not sentence or len(sentence) > 1000 or _UNCLEAR.search(sentence):
            continue
        evidence = sentence
        material = _article(sentence, host)
        defined = block.material_definition and re.search(r"\bMaterial\b", sentence)
        if defined and not material:
            material = defined[0]
        # A short licensing summary may defer its object to the very next scope declaration.
        if _SUMMARY.match(sentence):
            scope = re.match(
                r"this policy applies to (?:all|our|the) (?:site )?content\b", following, re.I
            )
            if (
                scope
                and (condition := _CONDITION.search(sentence))
                and not _UNCLEAR.search(following)
            ):
                found.append(
                    Finding(
                        "ai",
                        "visitor (implied)",
                        "training",
                        scope[0],
                        condition[0],
                        sentence + "\n" + scope[0],
                    )
                )
            continue
        if not material:
            continue
        if m := _DIRECT.match(sentence):
            actor = m["address"] or m["universal"]
            predicate = sentence[m.end() :].strip()
        elif _PASSIVE.match(sentence):
            actor = "user of material (implied)"
            predicate = sentence
        elif block.lead and _HEADING.fullmatch(block.lead):
            actor = "visitor (list addressee)"
            evidence = "\n".join(filter(None, (block.lead, block.material_definition, sentence)))
            predicate = sentence
        else:
            continue
        limit = _CONDITION.search(sentence)
        operative = sentence[: limit.start()] if limit else sentence
        # An unparsed exception cannot be silently discarded or called an absolute ban.
        if re.search(r"\b(?:except|unless|subject to|without (?!limitation\b))\b", operative, re.I):
            continue
        if re.search(
            r"\b(?:but(?! (?:is )?not limited to)|however|instead|whereas|rather than)\b",
            sentence,
            re.I,
        ):
            continue
        if not (_article(operative, host) or (defined and re.search(r"\bMaterial\b", operative))):
            continue  # Material in an exemption is not itself the target of a ban.
        condition_text = limit[0] if limit else None
        if (collect := _COLLECT.search(operative)) and re.match(
            r"^(?:engage in |bulk )?(?:scrap|crawl|bulk download|systematically collect)",
            predicate,
            re.I,
        ):
            found.append(Finding("scraping", actor, collect[0], material, condition_text, evidence))
        if (
            re.match(
                r"^(?:the use of|use\b|utili[sz]e\b|train|develop|fine[- ]tun)", predicate, re.I
            )
            and (train := _TRAIN.search(operative))
            and (model := _MODEL.search(operative, train.end()))
            and _MODEL_BRIDGE.fullmatch(operative[train.end() : model.start()])
        ):
            found.append(Finding("ai", actor, train[0], material, condition_text, evidence))
    return found


def read_passages(source: str, url: str, *, html: bool = False) -> list[Finding]:
    """Return individual evidenced clauses. Never collapse conflicting clauses to a permission."""
    if len(source) > 200_000:
        return []
    if html:
        parser = _Blocks()
        parser.feed(source)
        parser.close()
        blocks = parser.blocks if not parser.broken and not parser.stack else []
    else:
        blocks = []
        lead = ""
        definition = ""
        for line in source.splitlines():
            text = " ".join(line.split())
            if not text:
                continue
            if _HEADING.fullmatch(text):
                lead = text
                definition = ""
                continue
            # Unnumbered lists retain their introducer only through consecutive
            # imperative items separated by semicolons; a new sentence ends the list.
            numbered = bool(_BULLET.match(text))
            item = numbered or bool(lead and _LIST_VERB.match(text))
            blocks.append(Block(text, lead if item else "", definition if item else ""))
            definition = m[0] if item and (m := _DEFINITION.search(text)) else ""
            if not numbered and not (item and text.endswith(";")):
                lead = ""
    try:
        host = registrable_domain(urlsplit(url).hostname or "").split(".")[0]
    except ValueError:
        host = ""
    return [
        f
        for i, block in enumerate(blocks)
        for f in _read(block, blocks[i + 1].text if i + 1 < len(blocks) else "", host)
    ]


class _Blocks(HTMLParser):
    """Only a heading immediately followed by its sibling list governs the list items."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, bool, str, list[str]]] = []
        self.blocks: list[Block] = []
        self.last_heading = ""
        self.broken = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID:
            return
        if len(self.stack) > 96:
            self.broken = True
        parent = self.stack[-1] if self.stack else ("", False, "", [])
        lead = self.last_heading if tag in {"ul", "ol"} else ""
        if tag == "li" and parent[0] in {"ul", "ol"}:
            lead = parent[2]
        self.last_heading = ""
        hidden = any(
            k in {"hidden", "inert"}
            or (k == "aria-hidden" and v == "true")
            or (
                k == "style"
                and v
                and re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", v, re.I)
            )
            for k, v in attrs
        )
        blocked = parent[1] or hidden or tag in _EXCLUDED
        if blocked:
            # Never splice the fragments on either side of a quote/example/hidden phrase.
            for ancestor, _, _, chunks in reversed(self.stack):
                if ancestor not in _INLINE:
                    chunks.append("\0")
                    break
        self.stack.append((tag, blocked, lead, []))

    def handle_data(self, data: str) -> None:
        if not self.stack or self.stack[-1][1] or not data.strip():
            return
        self.last_heading = ""
        for tag, _, _, chunks in reversed(self.stack):
            if tag not in _INLINE:
                if tag in {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6"}:
                    chunks.append(data)
                break

    def handle_endtag(self, tag: str) -> None:
        if tag in _VOID:
            return
        if not self.stack or self.stack[-1][0] != tag:
            self.broken = True
            return
        _, blocked, lead, parts = self.stack.pop()
        text = " ".join("".join(parts).split())
        self.last_heading = ""
        if not blocked and text and "\0" not in text:
            self.blocks.append(Block(text, lead))
            if tag in {"h1", "h2", "h3", "h4", "h5", "h6"} and _HEADING.fullmatch(text):
                self.last_heading = text
        elif tag in {"section", "article", "aside", "nav", "footer", "main", "div"}:
            self.blocks.append(Block(""))  # no scope declarations across container boundaries
