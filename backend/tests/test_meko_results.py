"""Normalization of Meko context_search payloads (Cloud + local shapes)."""
from __future__ import annotations

from backend.meko_results import band_from_score, normalize_context_search


def test_band_thresholds():
    assert band_from_score(0.75) == "High"
    assert band_from_score(0.74) == "Mid"
    assert band_from_score(0.50) == "Mid"
    assert band_from_score(0.49) == "Low"
    assert band_from_score(None) == "Low"


def test_normalize_local_shape():
    raw = {
        "results": {
            "knowledge_base": [
                {"document_id": "chiller.md", "document_name": "equipment_chiller_manual.md",
                 "text": "Alarm code E3 means ...", "score": 0.81},
            ],
            "memory": [
                {"id": "mem-1", "memory": "Chiller #2 beeps 3 times...", "score": 0.7,
                 "metadata": {"date": "2026-06-12", "employee": "E05", "status": "private"},
                 "created_at": "2026-06-12T21:50:00Z"},
            ],
            "conversation": {"hits": [], "thread": []},
        }
    }
    out = normalize_context_search(raw)
    assert out["band"] == "High"
    assert out["score"] == 0.81
    assert out["buckets"] == {"memory": 1, "knowledge": 1, "conversation": 0}
    assert out["citations"][0].source == "knowledge"
    assert out["citations"][0].title == "equipment_chiller_manual.md"
    mem = [c for c in out["citations"] if c.source == "memory"][0]
    assert mem.ref == "mem-1"
    assert mem.date in ("2026-06-12T21:50:00Z", "2026-06-12")
    assert mem.author == "E05"


def test_normalize_cloud_style_match_quality_and_promoted_memory():
    raw = {
        "results": {
            "memory": [],
            "knowledge_base": [
                {"id": "m-01", "memory_id": "m-01", "memory": "Chiller #2 beeps 3 times...",
                 "document_name": "Learning: equipment_quirk", "score": 0.66,
                 "metadata": {"status": "promoted", "author": "E05", "date": "2026-06-12"}},
            ],
            "conversation": {
                "hits": [{"conversation_id": "conv-1", "title": "Shift log Jun 12", "text": "Night debrief: chiller fixed", "score": 0.55}],
                "thread": [],
            },
        },
        "match_quality": {"band": "high", "score": 0.66},
    }
    out = normalize_context_search(raw)
    assert out["band"] == "High"
    assert out["buckets"] == {"memory": 0, "knowledge": 1, "conversation": 1}
    k = out["citations"][0]
    assert k.status == "promoted" and k.author == "E05"
    conv = [c for c in out["citations"] if c.source == "conversation"][0]
    assert conv.title == "Shift log Jun 12"


def test_normalize_local_chunk_text_knowledge_item():
    raw = {
        "results": {
            "knowledge_base": [
                {"id": "chunk-1", "document_id": "doc-1",
                 "chunk_text": "Document: equipment_chiller_manual\nSection: Walk-in chiller #2 — alarm codes\n\n3 cycles of beeps → Call the manager.",
                 "distance": 0.32, "rerank_score": 0.98, "match_type": "hybrid"},
                {"id": "chunk-2", "document_id": "45ee47",
                 "chunk_text": "Chiller #2 beeps 3 times when the door isn't sealed.",
                 "metadata_filters": {"source": "memory", "memory_id": "mem-1"},
                 "rerank_score": 0.91},
            ],
            "memory": [],
            "conversation": {"hits": [], "thread": []},
        }
    }
    out = normalize_context_search(raw)
    assert out["band"] == "High"
    assert out["score"] == 0.98
    top = out["citations"][0]
    assert top.title == "equipment_chiller_manual"
    assert top.text.startswith("3 cycles of beeps")
    assert top.status == "document"
    promoted = out["citations"][1]
    assert promoted.status == "promoted"
    assert promoted.text.startswith("Chiller #2 beeps")


def test_empty_result_is_low_with_missing():
    out = normalize_context_search({"results": {"memory": [], "knowledge_base": [], "conversation": {"hits": [], "thread": []}}})
    assert out["citations"] == []
    assert out["band"] == "Low"
    assert "no_matching_context" in out["missing"]
