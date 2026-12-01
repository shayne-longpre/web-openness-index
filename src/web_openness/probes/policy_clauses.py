"""Short, explicit policy lead-ins governing an adjacent paragraph or flat HTML list."""

import re
from dataclasses import dataclass, field

_INLINE = {"a", "b", "em", "i", "span", "strong", "sup", "sub", "small", "u", "mark"}
_VOID = set(
    [
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    ]
)
_EXCLUDED = set(
    [
        "aside",
        "blockquote",
        "code",
        "dialog",
        "footer",
        "form",
        "head",
        "header",
        "nav",
        "pre",
        "q",
        "script",
        "style",
        "svg",
        "template",
    ]
)
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p"}
_READER_SUBJECT = (
    r"(?:you|authorized users?|customers?|subscribers?|"
    r"(?:the )?participating institutions?(?: and (?:its )?authorized users?)?)"
)
_OTHER_AUDIENCE = re.compile(
    r"(?:for |(?:instructions|terms|guidance) for )?(?:authors?|reviewers?|editors?|moderators?)"
    r"(?: and (?:authors?|reviewers?|editors?|moderators?))?[:.]?",
    re.I,
)
_PERMISSION = re.compile(
    r"(?:(?:[a-z]|\d+|[ivx]+)[.)]\s*)?(?:when you (?:need|require) (?:our )?"
    r"(?:written )?(?:permission|consent)|(?:uses?|activities) (?:that )?requir(?:e|ing) "
    r"(?:our )?(?:prior )?(?:written )?(?:permission|consent)|(?:prior )?(?:written )?"
    r"(?:permission|consent) (?:is )?required|you (?:must|need to) (?:obtain|get) "
    r"(?:our )?(?:prior )?(?:written )?(?:permission|consent)(?: (?:for|before) the following)?)"
    r"\s*[:.]?",
    re.I,
)
_PROHIBITION = re.compile(
    r"(?:(?:without|except with) [^:.;]{0,70}(?:permission|approval|consent),\s*)?"
    rf"(?:{_READER_SUBJECT} (?:agree (?:that you )?)?"
    r"(?:shall not|may not|must not|not to)|prohibited (?:uses|activities))\s*[:.]?",
    re.I,
)
_PASSIVE_CONTENT_LEAD = (
    r"(?:(?:unless|except when|except where)[^,]{0,140},\s*)?"
    r"(?<!user )(?<!your )(?<!third-party )(?<!third party )"
    r"(?:(?:our|the|this|any|the publisher['\u2019]s)\s+)?"
    r"(?:content|materials?|data|articles?|publications?)\b"
    r"(?:(?![;:]|\.\s).){0,180}?\b(?:may|must|shall|can)\s+not\s+be\s+"
    r"(?:used|copied|collected|accessed|extracted|reproduced)\s+for"
)
_PASSIVE_CONTENT_GOVERNOR = re.compile(rf"{_PASSIVE_CONTENT_LEAD}\s*[:.]?", re.I)
_PASSIVE_CONTENT_LIST_START = re.compile(rf"(?P<governor>{_PASSIVE_CONTENT_LEAD})\s*:\s*", re.I)
_CONTENT_GOVERNORS = {
    "content_prohibition": "prohibition",
    "content_qualified_restriction": "qualified_restriction",
}
_UNDERTAKING = re.compile(
    rf"\b{_READER_SUBJECT}\b[^:.;]{{0,180}}?"
    r"(?:(?:agree|undertake) (?:that you )?)?"
    r"(?:shall not|may not|must not|not to)\b",
    re.I,
)
_EXPLICIT_LIST = re.compile(r"\b(?:do|engage in|undertake) (?:any (?:of )?)?the following\b", re.I)
_QUALIFIER = re.compile(
    r"\b(?:except(?:ion)?|unless|absent|other than|with(?:out)? (?:our |their |express |"
    r"explicit |prior |written )*(?:consent|authorization|permission|approval|licen[cs]e))\b"
    r"|\bwithout\s+[^,.;:]{0,55}\b(?:consent|approval|permission|licen[cs]e)\b",
    re.I,
)
_NUMBERED = re.compile(r"^\s*(\d+(?:\.\d+)+|\d+)[.)]?\s+")
_LANGUAGE_SCOPE = re.compile(
    r"\b(?:for (?:authors?|reviewers?|editors?)|(?:they|we) (?:agree|promise|undertake)|"
    r"(?:say|says|said|claim|claims|example|illustration|hypothetical)|your own|"
    r"another publisher|other (?:sites?|publishers?)|third[- ]party material|"
    r"(?:your|users?(?:['\u2019]s?)?|uploaders?(?:['\u2019]s?)?) content)\b",
    re.I,
)
_ITEM = re.compile(
    r"^(?:\([\divx]+\)\s*|[\divx]+[.)]\s*)?(?:(?:bulk|systematic)\s+)?"
    r"(?:to use|use|using|training|train|"
    r"developing|develop|scrape|scraping|crawl|crawling|collect|copy|download|harvest|"
    r"extract|access|apply|conduct|automated access|data mining|text and data mining|any use)\b",
    re.I,
)
_CONTENT = re.compile(
    r"\b(?:our|the|this|these|any) (?:(?:subscribed|licensed|electronic) )?"
    r"(?:websites?|sites?|services?|content|articles?|materials?|data|products?)\b"
    r"|\b(?:on|to|through|of) (?:any )?[A-Z][\w-]*(?: [A-Z][\w-]*)? (?:Content|Sites)\b"
    r"|\b(?:any|these|our) (?:digital applications?|sites)\b",
    re.I,
)
_AI = re.compile(
    r"\b(?:train(?:ing)?|develop(?:ing)?|fine[- ]tun(?:e|ing)) (?:of )?"
    r"(?:(?:an?|any|the|our|your) )?(?:(?:any )?form of )?"
    r"(?:artificial intelligence|machine[- ]learning|"
    r"(?:generative )?ai(?: models?| systems?| tools?)?|large language models?|llms?)\b"
    r"|\b(?:ai|artificial intelligence|machine learning|model) training\b",
    re.I,
)
_AI_TOOL_USE = re.compile(
    r"\b(?:apply|use|using) (?:any )?(?:artificial intelligence|machine learning|generative ai)"
    r" (?:tools?|models?|technolog(?:y|ies))\b"
    r"|\b(?:training|development|operation)(?: (?:or|and) (?:training|development|operation))?"
    r" of (?:any |a |an )?(?:software|system|model)\b[^.;]{0,100}"
    r"\b(?:incorporates?|uses?|includes?) (?:any |an? )?(?:large language model|machine learning|"
    r"artificial intelligence|generative ai)\b",
    re.I,
)
_SCRAPE = re.compile(
    r"\b(?:scrap(?:e|ing)|crawl(?:ing|ers?)?|spiders?|robots?|scrapers?|data min(?:e|ing)|"
    r"automated (?:means|access|collection|extraction))\b",
    re.I,
)
_ABSTAIN = re.compile(
    r"\b(?:allowed|permitted|encouraged|you may|you can|not required|need not|example|"
    r"hypothetical|authors?|reviewers?|editors?|teach|discuss|critici[sz]e)\b",
    re.I,
)

# Complete policy archives are often plain text, so their list structure survives only as
# line breaks.  These expressions deliberately require all four parts of a useful rule:
# an operative restriction, publisher material, the measured activity, and (when present)
# a local exception.  A bare mention of scraping, models, training, or AI is not enough.
_RESTRICTION = re.compile(
    rf"\b(?:{_READER_SUBJECT}|users?|visitors?)\s+"
    r"(?:(?:may|must|shall|will)\s+not|"
    r"can(?:\s+not|not|['\u2019]t)|(?:agree|undertake)\s+not\s+to|"
    r"agree\s*:\s*not\s+to|are\s+(?:not\s+(?:allowed|permitted)\s+to|"
    r"(?:(?:strictly|expressly)\s+)?prohibited\s+from))\b"
    r"|\b(?:you|users?|visitors?)\s+may\s+only\s+(?:use|access)\b"
    r"|\b(?:do\s+not|don['\u2019]t)\s+use\b"
    r"|\bdoes\s+not\s+allow\s+(?:the\s+)?use\s+of\b"
    r"|\buse\s+no\s+(?:manual\s+or\s+)?automated\s+(?:means|software|devices?|tools?)\b"
    r"|\b(?:permitted|personal|non[- ]commercial)\s+use\b[^.;:]{0,80}"
    r"\bdoes\s+not\s+include\b"
    r"|\b(?:may|must|shall|can)\s+not\s+be\b"
    r"|\bneither\b[^.;:]{0,100}\bnor\s+(?:any\s+)?third part(?:y|ies)\s+"
    r"(?:is|are)\s+allowed\s+to\b"
    r"|\b(?:none\s+of\s+(?:(?:it|this|them)|(?:our|the publisher['\u2019]s)\s+"
    r"(?:content|materials?|data|articles?|publications?))|"
    r"no\s+(?:part|portion)\s+of\s+[^.;:]{1,80})"
    r"\s+(?:may|can|shall)\s+be\b"
    r"|\b(?:is|are)\s+(?:expressly\s+)?prohibited\b",
    re.I,
)
_MATERIAL = re.compile(
    r"\b(?:(?:our|the|this|these|any|its|publisher(?:'s)?)\s+)?"
    r"(?:services?|sites?|websites?|content|materials?|data|works?|articles?|information|"
    r"outputs?|corpora|corpus|forums?|products?)\b",
    re.I,
)
_SCRAPING_ACTIVITY = re.compile(
    r"\b(?:scrap(?:e|ed|ing)|crawl(?:ing|ers?)?|spiders?|robots?|scrapers?|data\s+mining|"
    r"automated\s+(?:means|access|collection|extraction|software|devices?|tools?))\b",
    re.I,
)
_AI_TERM = (
    r"(?:artificial\s+intelligence|machine[- ]learning|generative\s+AI|"
    r"large\s+language\s+models?|LLMs?|AI(?:\s+(?:systems?|models?|tools?|algorithms?|"
    r"services?|technolog(?:y|ies)))?)"
)
_AI_ACTION = (
    r"(?:train(?:ing)?|develop(?:ing|ment)?|fine[- ]?tun(?:e|ing)|ground(?:ing)?|"
    r"build(?:ing)?|creat(?:e|ing)|generat(?:e|ing)|inform(?:ing)?|test(?:ing)?|"
    r"validat(?:e|ing)|evaluat(?:e|ing)|benchmark(?:ing)?|improv(?:e|ing)|operat(?:e|ing|ion)|"
    r"commerciali[sz](?:e|ing|ation))"
)
_AI_ACTIVITY = re.compile(
    rf"\b{_AI_ACTION}\b(?:\s*,?\s*(?:(?:or|and)\s+)?\b{_AI_ACTION}\b)*"
    rf"(?:\s*\([^.;:]{{0,100}}\))?\s*,?\s*(?:of\s+)?"
    rf"(?:(?:an?|any|the|our|your|third[- ]party)\s+)?\b{_AI_TERM}\b"
    rf"|\b{_AI_TERM}\b[^.;:]{{0,80}}\b(?:train(?:ed|ing)?|develop(?:ed|ing|ment)?|"
    rf"fine[- ]?tun(?:ed|ing)|ground(?:ed|ing)|test(?:ed|ing)|validat(?:ed|ing)|"
    rf"improv(?:ed|ing|ement)|purposes?)\b"
    rf"|\b(?:training|fine[- ]?tuning)\s+(?:data|datasets?|corpora|corpus)\b"
    rf"[^.;:]{{0,60}}\b(?:for|of)\s+(?:(?:an?|any|the)\s+)?{_AI_TERM}\b"
    rf"|\b(?:corpora|corpus|datasets?)\b[^.;:]{{0,60}}\b{_AI_ACTION}\b"
    rf"\s+(?:(?:an?|any|the)\s+)?{_AI_TERM}\b",
    re.I,
)
_LOCAL_QUALIFIER = re.compile(
    r"\b(?:except(?:ion)?|unless|other\s+than|absent|subject\s+to|notwithstanding|"
    r"unauthori[sz]ed)\b"
    r"|\bas\s+permitted\s+by\b"
    r"|\b(?:may|shall)\s+not\s+be\s+commercially\b"
    r"|\bwithout\b(?!\s+(?:limitation|doubt)\b)[^.;:]{0,80}"
    r"\b(?:permission|consent|approv\w*|licen[cs]e|authori[sz]ation)\b"
    r"|\b(?:prior|express|explicit)(?:\s+written)?\s+"
    r"(?:permission|consent|approval|licen[cs]e|authori[sz]ation)\b",
    re.I,
)
_LIST_GOVERNOR = re.compile(
    rf"\b(?:{_READER_SUBJECT}|users?|visitors?)\s+"
    r"(?:(?:may|must|shall|will|can)\s+not|"
    r"(?:agree|undertake)\s+not\s+to|agree\s*:)",
    re.I,
)
_FOLLOWING_EXCEPTION = re.compile(
    r"^notwithstanding\b[^.;]{0,240}\b(?:grant|allow|permit|permission|exception)\w*\b",
    re.I,
)
_SERIES_GOVERNOR = re.compile(
    r"\b(?:that\s+)?you\s+(?:will|shall|must|may)\s+not\b",
    re.I,
)
_PUBLISHER_ACTOR = re.compile(
    r"\b(?:our|the publisher(?:'s)?)\s+(?:staff|employees?|editors?|journalists?)\s+"
    r"(?:may|must|shall|will|can|use|using|train|training|develop|developing)\b"
    r"|\bby\s+(?:our|the publisher(?:'s)?)\s+"
    r"(?:staff|employees?|editors?|journalists?)\b",
    re.I,
)
_NEGATIVE_ANAPHOR = re.compile(
    r"^(?:none\s+of\s+(?:it|this|them)|no\s+(?:part|portion)\s+of\b)",
    re.I,
)
_NON_PUBLISHER_REFERENT = re.compile(
    r"\b(?:third[- ]party|other (?:people|authors?|publishers?)|work of others|"
    r"(?:your|users?['\u2019]?)\s+(?:data|content|submissions?|information|messages?|"
    r"files?|passwords?|accounts?))\b",
    re.I,
)
_HARMFUL_AUTOMATED_COLLECTION = re.compile(
    r"\b(?:nor\s+may\s+(?:you|users?)|"
    r"(?:you|users?)\s+(?:may|must|shall|can)\s+not)\b"
    r"[^.;:]{0,240}\b(?:automatically|automated)\s+"
    r"(?:download|export|collect|extract)\b[^.;:]{0,140}"
    r"\b(?:content|materials?|data|articles?|publications?)\b[^.;:]{0,140}"
    r"\b(?:may|could|can|is likely to)\s+[^.;:]{0,80}"
    r"\b(?:interfere(?:\s+with)?|disrupt|burden|overload)\b[^.;:]{0,100}"
    r"\b(?:servers?|services?|systems?|sites?|websites?)\b",
    re.I,
)


def _governor(text: str) -> str:
    if _LANGUAGE_SCOPE.search(text) or text.startswith(('"', "\u201c", "\u2018")):
        return ""
    if _PERMISSION.fullmatch(text):
        return "permission"
    if _PASSIVE_CONTENT_GOVERNOR.fullmatch(text):
        scope = "qualified_restriction" if _QUALIFIER.search(text) else "prohibition"
        return f"content_{scope}"
    # An explicit list introduction (not merely a prohibition somewhere above an article).
    # A separate, earlier sentence in the same paragraph cannot supply the list's actor.
    tail = re.split(r"(?<=[.!?;])\s+", text)[-1]
    undertaking = _UNDERTAKING.search(tail)
    if _PROHIBITION.fullmatch(tail) or (
        undertaking
        and len(tail) <= 420
        and tail.endswith((":", "…", "..."))
        and (
            not tail[undertaking.end() :].strip(" :.…")
            or _EXPLICIT_LIST.search(tail[undertaking.end() :])
        )
    ):
        return "permission" if _QUALIFIER.search(tail) else "prohibition"
    return ""


def _number(text: str) -> tuple[str, int] | None:
    found = _NUMBERED.match(text)
    if not found or len(found[1]) > 30:
        return None
    group, _, index = found[1].rpartition(".")
    return group, int(index)


def _operative_text(text: str) -> str:
    # Never count an activity named only as the permitted exception. In a clause with a
    # carveout, preserve the leading prohibited action, but abstain on an ambiguous tail.
    # A search-index carveout can be followed by examples of still-prohibited purposes;
    # remove that bounded exception rather than discarding the later operative wording.
    text = re.sub(
        r"\bother than\b[^.;:]{0,160}\bsearch engine\b[^.;:]{0,80}"
        r"\bincluding(?: but not limited to)?\b",
        " including ",
        text,
        count=1,
        flags=re.I,
    )
    return re.split(
        r"\b(?:except(?: for)?|other than|unless|but (?:you )?(?:can|may))\b",
        text,
        maxsplit=1,
        flags=re.I,
    )[0]


def plain_text_policy_rules(text: str) -> set[tuple[str, str]]:
    """Return conservative rules from direct clauses and colon-led plain-text lists."""

    rules: set[tuple[str, str]] = set()
    normalized = " ".join(text.split())
    if _HARMFUL_AUTOMATED_COLLECTION.search(normalized):
        rules.add(("scraping", "qualified_restriction"))
    for found in _PASSIVE_CONTENT_LIST_START.finditer(normalized):
        scope = (
            "content_qualified_restriction"
            if _QUALIFIER.search(found["governor"])
            else "content_prohibition"
        )
        items = normalized[found.end() : found.end() + 1800]
        for item in re.split(r";\s*(?:\.\s*)?", items):
            item = re.split(r"(?<=[.!?])\s+", item, maxsplit=1)[0]
            if not _ITEM.search(item):
                break
            _add_governed_item(rules, item, scope)
    governor = ""
    remaining = 0
    blank_lines = 0
    lines = [" ".join(raw.split()) for raw in (text.splitlines() or [text])]
    for position, line in enumerate(lines):
        if not line:
            if governor and blank_lines == 0:
                blank_lines = 1
                continue
            governor = ""
            remaining = 0
            continue
        blank_lines = 0

        _add_line_rules(rules, line)
        if line.endswith(","):
            continuation = [line]
            for following in lines[position + 1 : position + 3]:
                if not following:
                    break
                continuation.append(following)
                if following.endswith((".", ";")):
                    break
            if len(continuation) > 1:
                _add_line_rules(rules, " ".join(continuation))

        words = line.split()
        heading = (
            len(words) <= 12
            and not line.endswith((".", ";", ":", ","))
            and (line.istitle() or line.isupper())
        )
        if governor and (heading or re.match(r"^(?:you|users?|visitors?)\b", line, re.I)):
            governor = ""
            remaining = 0
        if governor and remaining:
            _add_plain_rule(rules, f"{governor} {line}")
            remaining -= 1

        if line.rstrip().endswith(":") and _LIST_GOVERNOR.search(line):
            governor = line
            remaining = 32
        elif line.rstrip().endswith(";") and _SERIES_GOVERNOR.search(line):
            governor = "You agree:"
            remaining = 32

    return rules


def _add_line_rules(rules: set[tuple[str, str]], line: str) -> None:
    clauses = re.split(r"(?<=[.!?;])\s+", line)
    for index, clause in enumerate(clauses):
        previous = clauses[index - 1] if index else ""
        following = clauses[index + 1] if index + 1 < len(clauses) else ""
        context = ""
        material_context = ""
        if clause.lower().startswith("this means"):
            context = previous
        elif following.lower().startswith("this means") or _FOLLOWING_EXCEPTION.search(following):
            context = following
        if _NEGATIVE_ANAPHOR.search(clause):
            for candidate in reversed(clauses[max(0, index - 4) : index]):
                if _MATERIAL.search(candidate) and not _NON_PUBLISHER_REFERENT.search(candidate):
                    material_context = candidate
                    break
        _add_plain_rule(
            rules,
            clause,
            qualifier_context=context,
            material_context=material_context,
        )


def _add_plain_rule(
    rules: set[tuple[str, str]],
    clause: str,
    *,
    qualifier_context: str = "",
    material_context: str = "",
) -> None:
    contrasts = re.split(r"\s+\bbut\b\s+(?!(?:only|not\s+limited)\b)", clause, flags=re.I)
    if len(contrasts) > 1:
        for part in contrasts:
            _add_plain_rule(
                rules,
                part,
                qualifier_context=qualifier_context,
                material_context=material_context,
            )
        return
    restriction = _RESTRICTION.search(clause)
    scoped_clause = re.sub(r"\bfor example\b", "", clause, flags=re.I)
    if (
        _LANGUAGE_SCOPE.search(scoped_clause)
        or _PUBLISHER_ACTOR.search(clause)
        or restriction is None
        or not _MATERIAL.search(f"{clause} {material_context}")
    ):
        return
    operative = clause
    parts = re.split(
        r"\b(?:except for|other than|unless|but (?:you )?(?:can|may))\b",
        clause,
        maxsplit=1,
        flags=re.I,
    )
    if len(parts) > 1 and _RESTRICTION.search(parts[0]):
        operative = parts[0]
    scope = (
        "qualified_restriction"
        if _LOCAL_QUALIFIER.search(f"{clause} {qualifier_context}")
        else "prohibition"
    )
    if _SCRAPING_ACTIVITY.search(operative):
        rules.add(("scraping", scope))
    if _AI_ACTIVITY.search(operative):
        rules.add(("ai", scope))


def _add_governed_item(rules: set[tuple[str, str]], text: str, governing: str) -> None:
    operative = _operative_text(text)
    inherited_content = governing in _CONTENT_GOVERNORS
    scope = _CONTENT_GOVERNORS.get(governing, governing)
    if (
        not _ITEM.search(operative)
        or (not inherited_content and not _CONTENT.search(text))
        or _ABSTAIN.search(operative)
        or _LANGUAGE_SCOPE.search(text)
    ):
        return
    if _AI.search(operative) or _AI_TOOL_USE.search(operative):
        rules.add(("ai", scope))
    if _SCRAPE.search(operative):
        rules.add(("scraping", scope))


@dataclass(slots=True)
class _Frame:
    tag: str
    blocked: bool = False
    governing: str = ""
    next_sibling: str = ""
    chunks: list[str] = field(default_factory=list)
    length: int = 0
    audience_rank: int = 7
    series: tuple[str, int] | None = None
    series_scope: str = ""
    predecessor: tuple[str, int] | None = None


class ScopedPolicyClauses:
    """Do not carry a lead-in across sibling sections, tables, quotes, roles or documents."""

    def __init__(self) -> None:
        self.stack = [_Frame("root")]
        self.rules: set[tuple[str, str]] = set()
        self.disabled = False

    def start(self, tag: str) -> None:
        if self.disabled or tag in _INLINE:
            return
        parent = self.stack[-1]
        if tag in _VOID:
            if tag not in {"br", "wbr"}:
                parent.next_sibling = ""
            return
        if len(self.stack) >= 96:
            self.disabled = True
            return
        scope, parent.next_sibling = parent.next_sibling, ""
        predecessor = parent.series if tag == "p" else None
        if predecessor is not None:
            scope = parent.series_scope
        parent.series, parent.series_scope = None, ""
        if tag in _HEADINGS - {"p"} and int(tag[1]) <= parent.audience_rank < 7:
            parent.audience_rank = 7
        if parent.tag in {"ol", "ul"} and tag == "li":
            scope = parent.governing
        if parent.tag in _HEADINGS | {"li"}:
            parent.blocked = True  # complex/mixed content is not an unambiguous lead-in or item
        self.stack.append(
            _Frame(
                tag,
                parent.blocked or parent.audience_rank < 7 or tag in _EXCLUDED,
                scope if tag in {"p", "ol", "ul", "li"} else "",
                predecessor=predecessor,
            )
        )

    def data(self, text: str) -> None:
        if self.disabled or not text.strip():
            return
        current = self.stack[-1]
        current.next_sibling = ""  # intervening non-whitespace text, not the adjacent block
        current.series, current.series_scope = None, ""
        if not current.blocked and current.tag in _HEADINGS | {"li"}:
            current.length += len(text)
            if current.length <= 1800:
                current.chunks.append(text)
            else:
                current.blocked = True

    def end(self, tag: str) -> None:
        if self.disabled or tag in _INLINE or tag in _VOID or len(self.stack) == 1:
            return
        if self.stack[-1].tag != tag:
            self.disabled = True  # cannot safely recover quotation or sibling scope
            return
        frame = self.stack.pop()
        if frame.blocked or not frame.chunks:
            return
        text = " ".join("".join(frame.chunks).split())
        if frame.tag in _HEADINGS and _OTHER_AUDIENCE.fullmatch(text):
            self.stack[-1].audience_rank = int(frame.tag[1]) if frame.tag != "p" else 6
            return
        if frame.tag in _HEADINGS:
            self.stack[-1].next_sibling = _governor(text)
        number = _number(text) if frame.tag == "p" else None
        if frame.predecessor and (
            not number or number[0] != frame.predecessor[0] or number[1] <= frame.predecessor[1]
        ):
            return
        if number and frame.governing:
            self.stack[-1].series, self.stack[-1].series_scope = number, frame.governing
            text = _NUMBERED.sub("", text, count=1)
        if frame.governing and frame.tag in {"li", "p"}:
            governing = frame.governing
            if _QUALIFIER.search(text) and governing != "permission":
                governing = (
                    "content_qualified_restriction"
                    if governing in _CONTENT_GOVERNORS
                    else "qualified_restriction"
                )
            _add_governed_item(self.rules, text, governing)
