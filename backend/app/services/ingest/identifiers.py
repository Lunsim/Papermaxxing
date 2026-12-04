"""Turn whatever the user pasted into an arXiv id, a DOI, or a direct PDF URL."""

import re
from dataclasses import dataclass

# New-style (1706.03762, 2401.01234v2) and old-style (cs/0112017) arXiv ids.
_ARXIV_NEW = r"\d{4}\.\d{4,5}"
_ARXIV_OLD = r"[a-z\-]+(?:\.[A-Z]{2})?/\d{7}"
_ARXIV_ID = rf"(?:{_ARXIV_NEW}|{_ARXIV_OLD})"
_ARXIV_URL_RE = re.compile(rf"arxiv\.org/(?:abs|pdf|html|src)/({_ARXIV_ID})(?:v\d+)?", re.I)
_ARXIV_PREFIX_RE = re.compile(rf"^arxiv:\s*({_ARXIV_ID})(?:v\d+)?$", re.I)
_ARXIV_BARE_RE = re.compile(rf"^({_ARXIV_NEW})(?:v\d+)?$")
_DOI_RE = re.compile(r"(10\.\d{4,9}/[^\s\"<>]+)", re.I)


@dataclass
class Identifier:
    arxiv_id: str | None = None
    doi: str | None = None
    pdf_url: str | None = None  # a direct link to some other PDF

    @property
    def is_empty(self) -> bool:
        return not (self.arxiv_id or self.doi or self.pdf_url)


def parse_identifier(raw: str) -> Identifier:
    text = raw.strip()
    if not text:
        return Identifier()

    if m := _ARXIV_URL_RE.search(text):
        return Identifier(arxiv_id=m.group(1))
    if m := _ARXIV_PREFIX_RE.match(text):
        return Identifier(arxiv_id=m.group(1))
    if m := _ARXIV_BARE_RE.match(text):
        return Identifier(arxiv_id=m.group(1))

    if m := _DOI_RE.search(text):
        doi = m.group(1).rstrip(".,);]").lower()
        # arXiv DOIs (10.48550/arXiv.1706.03762) -> use arXiv directly.
        if am := re.match(rf"10\.48550/arxiv\.({_ARXIV_ID})", doi, re.I):
            return Identifier(arxiv_id=am.group(1), doi=doi)
        return Identifier(doi=doi)

    if re.match(r"^https?://", text, re.I):
        return Identifier(pdf_url=text)

    return Identifier()
