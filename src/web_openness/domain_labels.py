"""Exact-host review evidence. No guesses from URLs or propagation across tenants."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from web_openness.domains import canonical_hostname

# Broad directory classes such as Technology, General and Gaming alone cannot
# establish a site's role. Compare both facets; never infer a role from its topic.
AGREEMENT = {
    "News & Media": {("publisher", "news"), ("media", "news")},
    "Education": {("education", "education")},
    "Online Learning": {("education", "education")},
    "Government": {("government", "government")},
    "Shopping": {("commerce", "shopping"), ("marketplace", "shopping")},
    "Travel": {("travel", "travel")},
    "Finance": {("finance", "finance")},
    "Insurance": {("finance", "finance")},
    "Social Media": {("social", "social")},
    "Search Engines": {("search", "general")},
    "Reference": {("reference", "general")},
    "Weather": {("reference", "environment")},
    "Jobs & Careers": {("marketplace", "employment")},
    "Real Estate": {("marketplace", "real_estate")},
    "Video & Streaming": {("media", "entertainment")},
    "Music & Audio": {("media", "entertainment")},
    "Cloud & Hosting": {("hosting", "technology")},
    "Marketing & Advertising": {("advertising", "business")},
}

FUNCTIONS = Literal[
    "publisher",
    "forum",
    "social",
    "reference",
    "education",
    "research",
    "government",
    "nonprofit",
    "commerce",
    "marketplace",
    "business",
    "software",
    "search",
    "media",
    "games",
    "finance",
    "travel",
    "communication",
    "infrastructure",
    "hosting",
    "advertising",
    "adult",
    "gambling",
]
TOPICS = Literal[
    "general",
    "news",
    "technology",
    "business",
    "finance",
    "shopping",
    "health",
    "science",
    "education",
    "government",
    "law",
    "entertainment",
    "sports",
    "arts",
    "lifestyle",
    "travel",
    "games",
    "adult",
    "gambling",
    "social",
    "religion",
    "automotive",
    "real_estate",
    "employment",
    "food",
    "environment",
    "home",
]


class DomainLabel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    host: str
    kind: Literal["site", "infrastructure", "shared"]
    function: FUNCTIONS
    topic: TOPICS
    basis: str = Field(min_length=4)
    reference: HttpUrl | None = None
    evidence: Literal["role", "association", "legacy", "recognition"]
    directory: str | None = None
    university: str | None = None
    # A reviewed subset, not raw directory output. Tags must support both dimensions.
    supporting_tags: tuple[str, ...] = Field(default=(), min_length=2)
    hold: bool = False

    @property
    def status(self) -> str:
        if self.evidence == "legacy":
            return "legacy"
        if self.hold:
            return "candidate"
        match = (self.function, self.topic) in AGREEMENT.get(self.directory or "", set())
        university = self.university and self.function == self.topic == "education"
        agrees = bool(match or university or self.supporting_tags)
        if self.reference and self.evidence == "role":
            return "reference_and_agreement" if agrees else "reference"
        if agrees:
            return "agreement"
        return "candidate"

    def facets(self) -> dict[str, str]:
        # The putative kind is useful for auditing the frame, not an exclusion rule.
        values = {"label_status": self.status, "candidate_kind": self.kind}
        if self.status in {"reference_and_agreement", "reference", "agreement"}:
            values.update(reviewed_function=self.function, reviewed_topic=self.topic)
        return values


def load_labels(path: Path) -> dict[str, DomainLabel]:
    labels = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = DomainLabel.model_validate(json.loads(line))
        if canonical_hostname(row.host) != row.host or row.host in labels:
            raise ValueError("expected one annotation per canonical host")
        if row.evidence in {"role", "association"} and not row.reference:
            raise ValueError("missing supporting reference")
        if row.supporting_tags and (
            not row.directory
            or len({tag.strip().casefold() for tag in row.supporting_tags if tag.strip()}) < 2
        ):
            raise ValueError("supporting tags require a directory and distinct reviewed terms")
        if row.reference and (row.reference.username or row.reference.password):
            raise ValueError("credentials are not evidence")
        labels[row.host] = row
    return labels
