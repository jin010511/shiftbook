"""Normalize Meko search results into Shiftbook's citation cards.

Meko Cloud and the open-source local server return slightly different
envelopes, and every bucket has its own shape. The agents never touch raw Meko
payloads directly: they go through :func:`normalize_context_search`, which
always returns the same dictionary::

    {
      "citations": [Citation, ...],   # memory + knowledge + conversation hits
      "buckets": {"memory": n, "knowledge": n, "conversation": n},
      "band": "High" | "Mid" | "Low",
      "score": float | None,
      "missing": [str, ...],
    }

A citation card deliberately carries type, date, author and status so the UI
can honour Shiftbook's rule: **no answer without a source**.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Optional
import re

BAND_HIGH = 0.75
BAND_MID = 0.50


@dataclass
class Citation:
    source: str  # "memory" | "knowledge" | "conversation"
    ref: str
    text: str
    title: str = ""
    score: Optional[float] = None
    date: Optional[str] = None
    author: Optional[str] = None
    status: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def band_from_score(score: Optional[float]) -> str:
    """Meko's quality bands: High >= 0.75, Mid >= 0.50, Low otherwise."""
    if score is None:
        return "Low"
    if score >= BAND_HIGH:
        return "High"
    if score >= BAND_MID:
        return "Mid"
    return "Low"


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        # conversation bucket: {"hits": [...], "thread": [...]}
        if "hits" in value and isinstance(value["hits"], list):
            return value["hits"]
        return [value]
    return [value]


def _first_str(item: dict[str, Any], *keys: str) -> Optional[str]:
    for k in keys:
        value = item.get(k)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _metadata(item: dict[str, Any]) -> dict[str, Any]:
    meta = item.get("metadata") or item.get("meta") or {}
    if isinstance(meta, str):
        import json

        try:
            meta = json.loads(meta)
        except (ValueError, TypeError):
            meta = {}
    return meta if isinstance(meta, dict) else {}


def _citation_from_memory(item: dict[str, Any]) -> Optional[Citation]:
    if not isinstance(item, dict):
        return None
    text = _first_str(item, "memory", "text", "content")
    if not text:
        return None
    meta = _metadata(item)
    return Citation(
        source="memory",
        ref=str(item.get("id") or item.get("memory_id") or ""),
        text=text,
        title=_first_str(item, "title") or "Memory",
        score=_float(item.get("score")),
        date=_first_str(item, "created_at") or meta.get("date"),
        author=meta.get("author") or meta.get("employee") or item.get("agent_id"),
        status=meta.get("status") or ("promoted" if item.get("promoted") else "private"),
    )


def _citation_from_knowledge(item: dict[str, Any]) -> Optional[Citation]:
    if not isinstance(item, dict):
        return None
    text = _first_str(item, "chunk_text", "text", "content", "chunk", "memory")
    if not text:
        return None
    meta = _metadata(item)
    filters = item.get("metadata_filters") if isinstance(item.get("metadata_filters"), dict) else {}
    doc = _first_str(item, "document_name", "filename", "title", "source_uri") or "knowledge"
    # Local Meko knowledge chunks look like:
    #   "Document: equipment_chiller_manual\nSection: ...\n\n<content>"
    prefix = re.match(r"^Document:\s*(.+?)\n(?:Section:\s*(.+?)\n)?\s*\n", text)
    if prefix:
        doc = prefix.group(1).strip()
        text = text[prefix.end():]
    is_promoted_memory = (
        bool(item.get("memory_id"))
        or filters.get("source") == "memory"
        or meta.get("status") == "promoted"
        or doc.startswith("Learning")
    )
    if is_promoted_memory:
        meta = {**meta, **(filters or {})}
        if doc == "knowledge":
            doc = "Learning — promoted memory"
    score = item.get("rerank_score")
    if score is None:
        score = item.get("score")
    if score is None and item.get("distance") is not None:
        try:
            score = max(0.0, 1.0 - float(item["distance"]))
        except (TypeError, ValueError):
            score = None
    return Citation(
        source="knowledge",
        ref=str(item.get("document_id") or item.get("id") or doc),
        text=text,
        title=doc,
        score=_float(score),
        date=_first_str(item, "created_at") or meta.get("date") or meta.get("promoted_on"),
        author=meta.get("author") or meta.get("employee"),
        status="promoted" if is_promoted_memory else "document",
    )


def _citation_from_conversation(item: dict[str, Any]) -> Optional[Citation]:
    if not isinstance(item, dict):
        return None
    text = _first_str(item, "text", "content", "message", "output")
    if not text:
        return None
    meta = _metadata(item)
    return Citation(
        source="conversation",
        ref=str(item.get("conversation_id") or item.get("id") or ""),
        text=text,
        title=_first_str(item, "title") or "Conversation",
        score=_float(item.get("score")),
        date=_first_str(item, "created_at") or meta.get("date"),
        author=meta.get("employee") or item.get("agent_id"),
        status="conversation",
    )


def _float(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_band(result: dict[str, Any], top_score: Optional[float]) -> str:
    mq = result.get("match_quality")
    if isinstance(mq, dict):
        band = mq.get("band") or mq.get("quality")
        if isinstance(band, str) and band:
            return band.capitalize()
    if isinstance(mq, str) and mq:
        return mq.capitalize()
    return band_from_score(top_score)


def normalize_context_search(result: Any) -> dict[str, Any]:
    """Turn a raw Meko ``context_search`` payload into citation cards."""
    if not isinstance(result, dict):
        result = {"results": result}
    results = result.get("results") if isinstance(result.get("results"), dict) else result

    memory_items = _as_list(results.get("memory"))
    knowledge_items = _as_list(results.get("knowledge_base") or results.get("knowledge"))
    conversation_raw = results.get("conversation")
    if isinstance(conversation_raw, dict):
        conv_items = _as_list(conversation_raw.get("hits")) + _as_list(conversation_raw.get("thread"))
    else:
        conv_items = _as_list(conversation_raw)

    citations: list[Citation] = []
    for item in memory_items:
        c = _citation_from_memory(item)
        if c:
            citations.append(c)
    for item in knowledge_items:
        c = _citation_from_knowledge(item)
        if c:
            citations.append(c)
    for item in conv_items:
        c = _citation_from_conversation(item)
        if c:
            citations.append(c)

    citations.sort(key=lambda c: (c.score if c.score is not None else -1.0), reverse=True)
    scores = [c.score for c in citations if c.score is not None]
    top_score = max(scores) if scores else None
    band = _extract_band(result, top_score)

    missing: list[str] = []
    for key in ("missing", "gaps"):
        val = result.get(key)
        if isinstance(val, list):
            missing += [str(v) for v in val]
    if not citations:
        missing.append("no_matching_context")
    elif band == "Low":
        missing.append("low_confidence_match")

    buckets = {
        "memory": len([c for c in citations if c.source == "memory"]),
        "knowledge": len([c for c in citations if c.source == "knowledge"]),
        "conversation": len([c for c in citations if c.source == "conversation"]),
    }
    return {
        "citations": citations,
        "buckets": buckets,
        "band": band,
        "score": top_score,
        "missing": missing,
    }


def citations_to_dicts(citations: list[Citation]) -> list[dict[str, Any]]:
    """Serializable form for decision cards / briefs (drops the raw payload)."""
    return [c.to_dict() for c in citations]
