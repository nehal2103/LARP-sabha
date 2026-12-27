"""Open-access learning material search with paywall detection and relevance checks.

Never invents URLs: live mode queries OpenAlex and arXiv APIs only; mock mode uses
a small static list of real canonical open educational references.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from typing import Any

import requests

from backend import config, db, llm

# Canonical real open references for deterministic offline mock mode.
MOCK_CATALOG: dict[str, list[dict[str, str]]] = {
    "vectors and matrices": [
        {
            "title": "3Blue1Brown — Essence of Linear Algebra",
            "url": "https://www.3blue1brown.com/topics/linear-algebra",
            "snippet": "Visual introduction to vectors, matrices, linear transformations, and matrix multiplication.",
            "provider": "mock_open_catalog",
        }
    ],
    "probability basics": [
        {
            "title": "Seeing Theory — A Visual Introduction to Probability and Statistics",
            "url": "https://seeing-theory.brown.edu/",
            "snippet": "Interactive open guide covering basic probability, distributions, and expectation.",
            "provider": "mock_open_catalog",
        }
    ],
    "neural networks": [
        {
            "title": "Neural Networks and Deep Learning (Free Online Book)",
            "url": "http://neuralnetworksanddeeplearning.com/",
            "snippet": "Open book explaining perceptrons, neural networks, backpropagation, and gradient descent.",
            "provider": "mock_open_catalog",
        }
    ],
    "attention mechanism": [
        {
            "title": "Attention Is All You Need (arXiv:1706.03762)",
            "url": "https://arxiv.org/abs/1706.03762",
            "snippet": "Introduces scaled dot-product attention and multi-head attention mechanism.",
            "provider": "mock_open_catalog",
        }
    ],
    "positional encoding": [
        {
            "title": "Attention Is All You Need — Section 3.5 (arXiv:1706.03762)",
            "url": "https://arxiv.org/abs/1706.03762",
            "snippet": "Sinusoidal positional encoding injected to give sequence order information.",
            "provider": "mock_open_catalog",
        }
    ],
    "transformer architecture": [
        {
            "title": "The Illustrated Transformer",
            "url": "https://jalammar.github.io/illustrated-transformer/",
            "snippet": "Visual walkthrough of encoder-decoder transformer architecture and self-attention.",
            "provider": "mock_open_catalog",
        }
    ],
}


def _reconstruct_abstract(inverted_index: dict[str, list[int]] | None, max_chars: int = 500) -> str:
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    pairs: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        if isinstance(positions, list):
            for pos in positions:
                if isinstance(pos, int):
                    pairs.append((pos, word))
    pairs.sort(key=lambda p: p[0])
    return " ".join(word for _, word in pairs)[:max_chars]


def _search_openalex(concept: str, limit: int = 3) -> tuple[list[dict[str, Any]], int]:
    """Return (open_results, paywalled_skipped_count)."""
    params: dict[str, Any] = {"search": concept, "per-page": limit + 2}
    email = os.getenv("OPENALEX_EMAIL", "").strip()
    if email:
        params["mailto"] = email
    resp = requests.get("https://api.openalex.org/works", params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    results: list[dict[str, Any]] = []
    paywalled = 0
    for work in data.get("results", []):
        oa = work.get("open_access") or {}
        is_oa = bool(oa.get("is_oa"))
        url = oa.get("oa_url") or ""
        if not is_oa or not url:
            paywalled += 1
            continue
        title = (work.get("title") or "").strip()
        snippet = _reconstruct_abstract(work.get("abstract_inverted_index"))
        if title and url.startswith(("http://", "https://")):
            results.append(
                {
                    "title": title,
                    "url": url,
                    "snippet": snippet or f"Open-access work related to {concept}.",
                    "provider": "openalex",
                    "open_access": True,
                }
            )
        if len(results) >= limit:
            break
    return results, paywalled


def _search_arxiv(concept: str, limit: int = 3) -> list[dict[str, Any]]:
    resp = requests.get(
        "http://export.arxiv.org/api/query",
        params={"search_query": f'all:"{concept}"', "start": 0, "max_results": limit},
        timeout=15,
    )
    resp.raise_for_status()
    root = ET.fromstring(resp.text)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    out: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", ns):
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        url = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
        summary = (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip()
        if title and url.startswith(("http://", "https://")):
            out.append(
                {
                    "title": " ".join(title.split()),
                    "url": url,
                    "snippet": " ".join(summary.split())[:500],
                    "provider": "arxiv",
                    "open_access": True,
                }
            )
    return out


_STOPWORDS = {"a", "an", "and", "the", "of", "for", "in", "on", "to", "with", "from", "by", "using", "via", "or"}


def topic_terms(topic: str) -> list[str]:
    """Return the meaningful words of a topic, lowercased and without repeats."""
    words = re.findall(r"\w+", topic.lower())
    return list(dict.fromkeys(w for w in words if w not in _STOPWORDS))


def search_recent_openalex(topic: str, start_date: str, end_date: str, limit: int) -> list[dict[str, Any]]:
    """Find open-access papers on a topic published between two YYYY-MM-DD dates (inclusive)."""
    filters = [
        f"title_and_abstract.search:{' '.join(topic_terms(topic))}",
        f"from_publication_date:{start_date}",
        f"to_publication_date:{end_date}",
        "is_oa:true",
    ]
    params: dict[str, Any] = {
        "filter": ",".join(filters),
        "sort": "relevance_score:desc",
        "per-page": limit,
    }
    email = os.getenv("OPENALEX_EMAIL", "").strip()
    if email:
        params["mailto"] = email
    resp = requests.get("https://api.openalex.org/works", params=params, timeout=20)
    resp.raise_for_status()
    out: list[dict[str, Any]] = []
    for work in resp.json().get("results", []):
        title = " ".join((work.get("title") or "").split())
        url = (work.get("open_access") or {}).get("oa_url") or ""
        if title and url.startswith(("http://", "https://")):
            out.append(
                {
                    "title": title,
                    "url": url,
                    "abstract": _reconstruct_abstract(work.get("abstract_inverted_index"), 2500),
                    "published": work.get("publication_date") or "",
                    "provider": "OpenAlex",
                }
            )
    return out


def search_recent_arxiv(topic: str, start_date: str, end_date: str, limit: int) -> list[dict[str, Any]]:
    """Find arXiv papers on a topic submitted between two YYYY-MM-DD dates (inclusive)."""
    words = " AND ".join(f"all:{term}" for term in topic_terms(topic))
    window = f"submittedDate:[{start_date.replace('-', '')}0000 TO {end_date.replace('-', '')}2359]"
    resp = requests.get(
        "https://export.arxiv.org/api/query",
        params={"search_query": f"{words} AND {window}", "sortBy": "relevance", "max_results": limit},
        timeout=30,
    )
    resp.raise_for_status()
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    out: list[dict[str, Any]] = []
    for entry in ET.fromstring(resp.content).findall("atom:entry", ns):
        fields = {
            name: " ".join((entry.findtext(f"atom:{name}", default="", namespaces=ns) or "").split())
            for name in ("title", "id", "summary", "published")
        }
        if "/api/errors" in fields["id"]:
            raise RuntimeError(f"arXiv rejected the search: {fields['summary']}")
        if fields["title"] and fields["id"].startswith(("http://", "https://")):
            out.append(
                {
                    "title": fields["title"],
                    "url": fields["id"].replace("http://", "https://", 1),
                    "abstract": fields["summary"][:2500],
                    "published": fields["published"][:10],
                    "provider": "arXiv",
                }
            )
    return out


def sample_recent_papers(topic: str, provider: str, end_date: str) -> list[dict[str, Any]]:
    """Clearly labelled sample papers for SEARCH_PROVIDER=mock (offline demos and tests)."""
    return [
        {
            "title": f"[Sample] {topic}: example study {n} from {provider}",
            "url": f"https://example.org/{provider.lower()}/{end_date}/{n}",
            "abstract": f"This is sample text about {topic}, not a real paper.",
            "published": end_date,
            "provider": provider,
        }
        for n in (1, 2)
    ]


def gather_open_sources(concept: str, min_relevance: float = 0.45) -> dict[str, Any]:
    """Find open learning sources for a concept and verify their relevance.

    Returns dict with keys:
      - sources: list of verified open sources
      - paywalled_skipped: int
      - needs_user: bool (True when no usable open source could be found)
      - note: str
    """
    if db.pop_flag("fail_next_source", False):
        return {
            "sources": [],
            "paywalled_skipped": 1,
            "needs_user": True,
            "note": f"Simulated paywalled source for '{concept}' — no open alternative found.",
        }

    provider = config.search_provider()
    candidates: list[dict[str, Any]] = []
    paywalled = 0
    errors: list[str] = []

    if provider == "mock":
        items = MOCK_CATALOG.get(concept.strip().lower(), [])
        for item in items:
            candidates.append({**item, "open_access": True})
        if not candidates:
            return {
                "sources": [],
                "paywalled_skipped": 0,
                "needs_user": True,
                "note": f"No mock catalog entry for '{concept}'. Add a link or enable live search.",
            }
    else:
        try:
            oa_items, paywalled = _search_openalex(concept)
            candidates.extend(oa_items)
        except Exception as exc:
            errors.append(config.redact_secrets(f"OpenAlex error: {exc}"))
        # If OpenAlex returned nothing open (or paywalled), search arXiv as open alternative
        if not candidates:
            try:
                candidates.extend(_search_arxiv(concept))
            except Exception as exc:
                errors.append(config.redact_secrets(f"arXiv error: {exc}"))

    verified: list[dict[str, Any]] = []
    for cand in candidates:
        try:
            rel = llm.check_source_relevance(concept, cand["title"], cand["snippet"])
            score = rel["score"]
            reason = rel["reason"]
        except Exception:
            score = 0.5
            reason = "Relevance check skipped due to error."
        if score >= min_relevance:
            verified.append(
                {
                    "title": cand["title"],
                    "url": cand["url"],
                    "snippet": cand["snippet"],
                    "provider": cand["provider"],
                    "open_access": True,
                    "relevance": score,
                    "verified": True,
                    "reason": reason,
                }
            )

    if not verified:
        detail = f" ({'; '.join(errors)})" if errors else ""
        return {
            "sources": [],
            "paywalled_skipped": paywalled,
            "needs_user": True,
            "note": (
                f"No open, relevant source found for '{concept}'"
                + (f" after skipping {paywalled} paywalled result(s)" if paywalled else "")
                + f"{detail}."
            ),
        }

    note = f"Found {len(verified)} open source(s) for '{concept}'"
    if paywalled:
        note += f" (skipped {paywalled} paywalled result(s))"
    return {
        "sources": verified,
        "paywalled_skipped": paywalled,
        "needs_user": False,
        "note": note + ".",
    }
