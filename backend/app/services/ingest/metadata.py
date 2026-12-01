"""Paper metadata from Semantic Scholar (title, abstract, TLDR), with arXiv and
Crossref as fallbacks (PLAN.md §6.1 step 2). All calls are best-effort: any
failure returns None so ingest can continue.

Privacy: requests carry only the paper identifier / title and a generic
User-Agent — never anything about the user.
"""

import html
import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)

USER_AGENT = "Papermaxxing/0.1 (academic reading app)"
S2_BASE = "https://api.semanticscholar.org/graph/v1"
S2_FIELDS = "title,authors,year,venue,abstract,tldr,externalIds,openAccessPdf"
TIMEOUT = httpx.Timeout(15.0, connect=5.0)


@dataclass
class Metadata:
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    tldr: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    s2_id: str | None = None
    open_pdf_url: str | None = None
    source: str = ""

    def merge_missing(self, other: "Metadata | None") -> "Metadata":
        """Fill empty fields from another result (self wins)."""
        if other:
            for k, v in other.__dict__.items():
                if k != "source" and not getattr(self, k) and v:
                    setattr(self, k, v)
        return self


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    text = re.sub(r"<[^>]+>", " ", text)  # strip JATS / HTML tags
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    return text or None


# ---------- Semantic Scholar ----------

def _s2_get(path: str, params: dict | None = None) -> dict | None:
    headers = {}
    if key := get_settings().s2_api_key:
        headers["x-api-key"] = key
    with _client() as c:
        for attempt in range(3):  # the keyless pool rate-limits often
            try:
                r = c.get(f"{S2_BASE}{path}", params=params, headers=headers)
            except httpx.HTTPError as e:
                log.info("S2 request failed: %s", e)
                return None
            if r.status_code == 429:
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code != 200:
                return None
            return r.json()
    return None


def _from_s2(d: dict) -> Metadata:
    ext = d.get("externalIds") or {}
    return Metadata(
        title=_clean(d.get("title")),
        authors=[a["name"] for a in d.get("authors") or [] if a.get("name")],
        year=d.get("year"),
        venue=d.get("venue") or None,
        abstract=_clean(d.get("abstract")),
        tldr=_clean((d.get("tldr") or {}).get("text")),
        doi=(ext.get("DOI") or "").lower() or None,
        arxiv_id=ext.get("ArXiv"),
        s2_id=d.get("paperId"),
        open_pdf_url=(d.get("openAccessPdf") or {}).get("url") or None,
        source="semantic_scholar",
    )


def s2_lookup(*, arxiv_id: str | None = None, doi: str | None = None) -> Metadata | None:
    pid = f"arXiv:{arxiv_id}" if arxiv_id else f"DOI:{doi}" if doi else None
    if not pid:
        return None
    d = _s2_get(f"/paper/{pid}", {"fields": S2_FIELDS})
    return _from_s2(d) if d else None


def s2_match_title(title: str) -> Metadata | None:
    d = _s2_get("/paper/search/match", {"query": title[:300], "fields": S2_FIELDS})
    data = (d or {}).get("data") or []
    return _from_s2(data[0]) if data else None


# ---------- arXiv ----------

_ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def arxiv_lookup(arxiv_id: str) -> Metadata | None:
    try:
        with _client() as c:
            r = c.get("https://export.arxiv.org/api/query", params={"id_list": arxiv_id})
        r.raise_for_status()
        entry = ET.fromstring(r.text).find("a:entry", _ATOM)
    except (httpx.HTTPError, ET.ParseError) as e:
        log.info("arXiv lookup failed: %s", e)
        return None
    if entry is None or entry.find("a:title", _ATOM) is None:
        return None
    published = entry.findtext("a:published", default="", namespaces=_ATOM)
    return Metadata(
        title=_clean(entry.findtext("a:title", namespaces=_ATOM)),
        authors=[_clean(a.findtext("a:name", namespaces=_ATOM)) or "" for a in entry.findall("a:author", _ATOM)],
        year=int(published[:4]) if published[:4].isdigit() else None,
        abstract=_clean(entry.findtext("a:summary", namespaces=_ATOM)),
        doi=(entry.findtext("arxiv:doi", namespaces=_ATOM) or "").lower() or None,
        arxiv_id=arxiv_id,
        venue="arXiv",
        source="arxiv",
    )


def arxiv_pdf_url(arxiv_id: str) -> str:
    return f"https://arxiv.org/pdf/{arxiv_id}"


# ---------- Crossref ----------

def crossref_lookup(doi: str) -> Metadata | None:
    try:
        with _client() as c:
            r = c.get(f"https://api.crossref.org/works/{doi}")
        if r.status_code != 200:
            return None
        m = r.json()["message"]
    except (httpx.HTTPError, ValueError, KeyError) as e:
        log.info("Crossref lookup failed: %s", e)
        return None
    parts = ((m.get("issued") or {}).get("date-parts") or [[None]])[0]
    return Metadata(
        title=_clean((m.get("title") or [None])[0]),
        authors=[" ".join(x for x in (a.get("given"), a.get("family")) if x) for a in m.get("author") or []],
        year=parts[0] if parts else None,
        venue=_clean((m.get("container-title") or [None])[0]),
        abstract=_clean(m.get("abstract")),
        doi=doi,
        source="crossref",
    )


def lookup(*, arxiv_id: str | None = None, doi: str | None = None, title: str | None = None) -> Metadata | None:
    """Best available metadata: Semantic Scholar first, then arXiv / Crossref fill the gaps."""
    meta = s2_lookup(arxiv_id=arxiv_id, doi=doi) if (arxiv_id or doi) else None
    if meta is None and title:
        meta = s2_match_title(title)
    arxiv_id = arxiv_id or (meta.arxiv_id if meta else None)
    doi = doi or (meta.doi if meta else None)
    if arxiv_id and (meta is None or not meta.abstract):
        meta = (meta or Metadata()).merge_missing(arxiv_lookup(arxiv_id)) if meta else arxiv_lookup(arxiv_id)
    if doi and (meta is None or not meta.title):
        meta = (meta or Metadata()).merge_missing(crossref_lookup(doi)) if meta else crossref_lookup(doi)
    return meta
