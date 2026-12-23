"""Deterministic in-memory Meko double for tests and offline demos.

It mirrors the Meko MCP call surface the agents use (open_conversation,
context_search, memory_add, memory_promote, conversation_add_message,
artifact_put, artifact_get, track_token_usage) with a lightweight keyword
scorer. No network, no quota.

Real Meko semantics it reproduces:
  * a memory starts private (memory bucket)
  * memory_promote makes it a shared Learning (knowledge bucket, removed from
    the private memory bucket)
  * context_search returns separate memory / knowledge_base / conversation buckets
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Optional

from .meko_mcp import MekoError
from .meko_results import band_from_score

APP_DIR = Path(__file__).resolve().parents[1]
DEFAULT_MEMORIES_FILE = APP_DIR / "memories" / "memories.json"
DEFAULT_KB_DIR = APP_DIR / "kb"

_STOPWORDS = {
    "a", "an", "the", "is", "are", "am", "was", "were", "be", "been", "being",
    "to", "of", "in", "on", "at", "for", "and", "or", "with", "what", "should",
    "i", "do", "does", "did", "how", "can", "my", "it", "its", "this", "that",
    "we", "you", "your", "after", "before", "from", "by", "as", "if", "not",
    "have", "has", "had", "when", "where", "who", "which", "there", "here",
    "about", "into", "than", "then", "so", "but", "will", "would", "could",
    "need", "please", "tell", "me", "fix", "what's", "whats",
}
_TOKEN_MAP = {
    "three": "3", "two": "2", "one": "1", "four": "4", "five": "5",
    "ten": "10", "twenty": "20",
    "beeping": "beep", "beeps": "beep", "beeped": "beep",
    "times": "time", "drivers": "driver", "refunds": "refund",
    "chillers": "chiller", "orders": "order", "alarms": "alarm",
    "opened": "open", "opening": "open", "closing": "close", "closed": "close",
    "items": "item", "rules": "rule", "days": "day", "questions": "question",
    "sources": "source", "papers": "paper", "rolls": "roll",
    "minutes": "minute", "batteries": "battery",
}


def _tokens(text: str) -> set[str]:
    out: set[str] = set()
    for raw in re.findall(r"[A-Za-z0-9가-힣]+", text.lower()):
        tok = _TOKEN_MAP.get(raw, raw)
        if len(tok) > 4 and tok.endswith("ing"):
            tok = tok[:-3]
        elif len(tok) > 4 and tok.endswith("es") and not tok.endswith("ses"):
            tok = tok[:-2]
        elif len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
            tok = tok[:-1]
        if tok in _STOPWORDS or len(tok) < 2:
            continue
        out.add(tok)
    return out


def _score(query_tokens: set[str], text: str) -> float:
    if not query_tokens:
        return 0.0
    tt = _tokens(text)
    if not tt:
        return 0.0
    overlap = len(query_tokens & tt)
    if overlap == 0:
        return 0.0
    # partial credit for long token stems appearing inside a word
    partial = 0
    for qt in query_tokens - tt:
        if len(qt) >= 5 and any(qt in t or t in qt for t in tt if len(t) >= 4):
            partial += 1
    raw = (overlap + 0.5 * partial) / max(1, len(query_tokens))
    return round(min(1.0, raw * 0.9), 4)


class FakeMeko:
    """In-memory stand-in for :class:`backend.meko_mcp.MekoClient`."""

    def __init__(self, seed_memories: bool = True, seed_kb: bool = True):
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.conversations: dict[str, dict[str, Any]] = {}
        self.messages: list[dict[str, Any]] = []
        self.memories: list[dict[str, Any]] = []
        self.documents: list[dict[str, Any]] = []
        self.artifacts: dict[str, dict[str, Any]] = {}
        self.token_usage: list[dict[str, Any]] = []
        self.selflearning_enabled = False
        self._seq = 0
        if seed_memories:
            self.load_seed_memories()
        if seed_kb:
            self.load_kb()

    # -- seeding ------------------------------------------------------------
    def load_seed_memories(self, path: Optional[Path] = None) -> None:
        p = path or DEFAULT_MEMORIES_FILE
        doc = json.loads(Path(p).read_text(encoding="utf-8"))
        for m in doc["memories"]:
            self.memories.append({
                "id": m["id"],
                "memory": m["text"],
                "status": m["status"],
                "metadata": {
                    "date": m.get("created_on"),
                    "author": m.get("author_employee_id"),
                    "claim_type": m.get("claim_type"),
                    "status": m["status"],
                },
                "created_at": m.get("created_on"),
            })

    def load_kb(self, kb_dir: Optional[Path] = None) -> None:
        d = Path(kb_dir) if kb_dir else DEFAULT_KB_DIR
        if not d.exists():
            return
        for path in sorted(d.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            self.documents.append({
                "document_id": path.name,
                "document_name": path.name,
                "text": text,
            })

    # -- helpers -----------------------------------------------------------
    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _record(self, name: str, arguments: dict[str, Any]) -> None:
        self.calls.append((name, dict(arguments)))

    # -- conversation ------------------------------------------------------
    def open_conversation(
        self,
        title: str,
        agent_id: str,
        session_id: str = "",
        metadata: Optional[dict[str, Any]] = None,
    ) -> str:
        self._record("conversation_create", {"title": title, "agent_id": agent_id, "session_id": session_id})
        if session_id:
            for cid, conv in self.conversations.items():
                if conv.get("session_id") == session_id and conv.get("agent_id") == agent_id:
                    return cid
        cid = f"conv-{self._next_seq():04d}"
        self.conversations[cid] = {
            "id": cid, "title": title, "agent_id": agent_id,
            "session_id": session_id, "metadata": metadata or {},
        }
        return cid

    def conversation_add_message(
        self,
        conversation_id: str,
        input: str,
        output: str,
        agent_id: str = "scribe",
        reasoning: Optional[str] = None,
        plan: Optional[list[str]] = None,
        metadata: Optional[str] = None,
        seed: Optional[str] = None,
        **kw: Any,
    ) -> dict[str, Any]:
        self._record("conversation_add_message", {"conversation_id": conversation_id, "input": input})
        if conversation_id not in self.conversations:
            raise MekoError("conversation_not_found")
        if seed:
            for m in self.messages:
                if m.get("seed") == seed and m["conversation_id"] == conversation_id:
                    return {"status": "accepted", "message_id": m["message_id"], "conversation_id": conversation_id}
        mid = f"msg-{self._next_seq():04d}"
        self.messages.append({
            "message_id": mid, "conversation_id": conversation_id, "agent_id": agent_id,
            "input": input, "output": output, "reasoning": reasoning, "plan": plan,
            "metadata": json.loads(metadata) if isinstance(metadata, str) and metadata else metadata,
            "seed": seed,
        })
        return {"status": "accepted", "message_id": mid, "conversation_id": conversation_id}

    # -- memory ------------------------------------------------------------
    def memory_add(self, text: str, agent_id: str = "scribe", conversation_id: Optional[str] = None, metadata: Optional[str] = None, **kw: Any) -> dict[str, Any]:
        self._record("memory_add", {"text": text, "agent_id": agent_id})
        meta = json.loads(metadata) if isinstance(metadata, str) and metadata else (metadata or {})
        mid = f"mem-{self._next_seq():04d}"
        self.memories.append({
            "id": mid, "memory": text, "status": "private",
            "metadata": {**meta, "meko_agent_id": agent_id, "meko_conversation_id": conversation_id},
            "created_at": "2026-06-21T22:00:00+09:00", "agent_id": agent_id,
        })
        return {"results": [{"id": mid, "memory": text, "event": "ADD", "role": "user"}]}

    def memory_promote(self, memory_ids: list[str], agent_id: str = "manager", conversation_id: Optional[str] = None, **kw: Any) -> dict[str, Any]:
        self._record("memory_promote", {"memory_ids": list(memory_ids), "agent_id": agent_id})
        promoted = []
        for m in self.memories:
            if m["id"] in memory_ids:
                m["status"] = "promoted"
                m["metadata"]["status"] = "promoted"
                promoted.append(m["id"])
        return {"promoted": promoted, "count": len(promoted)}

    def memory_search(self, query: str, agent_id: str = "recall", conversation_id: Optional[str] = None, limit: int = 10, **kw: Any) -> dict[str, Any]:
        self._record("memory_search", {"query": query})
        qt = _tokens(query)
        scored = []
        for m in self.memories:
            if m["status"] == "promoted":
                continue  # promoted memories leave the private memory store
            s = _score(qt, m["memory"])
            if s >= 0.15:
                scored.append({
                    "id": m["id"], "memory": m["memory"], "score": s,
                    "metadata": m["metadata"], "created_at": m["created_at"],
                })
        scored.sort(key=lambda x: x["score"], reverse=True)
        return {"results": scored[:limit]}

    # -- context search ----------------------------------------------------
    def context_search(self, query: str, agent_id: str = "recall", conversation_id: Optional[str] = None, limit: int = 8, **kw: Any) -> dict[str, Any]:
        self._record("context_search", {"query": query, "agent_id": agent_id})
        qt = _tokens(query)
        memories = []
        for m in self.memories:
            if m["status"] != "private":
                continue
            s = _score(qt, m["memory"])
            if s >= 0.15:
                memories.append({
                    "id": m["id"], "memory": m["memory"], "score": s,
                    "metadata": m["metadata"], "created_at": m["created_at"],
                    "agent_id": m.get("agent_id", "scribe"),
                })
        knowledge = []
        for d in self.documents:
            s = _score(qt, d["text"])
            if s >= 0.15:
                knowledge.append({
                    "document_id": d["document_id"], "document_name": d["document_name"],
                    "text": _best_snippet(d["text"], qt), "score": s,
                })
        for m in self.memories:
            if m["status"] != "promoted":
                continue
            s = _score(qt, m["memory"])
            if s >= 0.15:
                knowledge.append({
                    "id": m["id"], "memory_id": m["id"], "document_name": "Learning: " + (m["metadata"].get("claim_type") or "memory"),
                    "text": m["memory"], "score": s, "metadata": m["metadata"], "created_at": m["created_at"],
                })
        memories.sort(key=lambda x: x["score"], reverse=True)
        knowledge.sort(key=lambda x: x["score"], reverse=True)
        max_score = 0.0
        if memories:
            max_score = max(max_score, memories[0]["score"])
        if knowledge:
            max_score = max(max_score, knowledge[0]["score"])
        return {
            "results": {
                "knowledge_base": knowledge[:limit],
                "memory": memories[:limit],
                "conversation": {"hits": [], "thread": []},
            },
            "match_quality": {"band": band_from_score(max_score or None), "score": max_score or None},
        }

    # -- artifacts ---------------------------------------------------------
    def artifact_put(self, filename: str, content_base64: str, content_type: str = "text/markdown", agent_id: str = "handover", conversation_id: Optional[str] = None, **kw: Any) -> dict[str, Any]:
        self._record("artifact_put", {"filename": filename, "agent_id": agent_id})
        raw = base64.b64decode(content_base64)
        h = hashlib.sha256(raw).hexdigest()
        self.artifacts[h] = {
            "content_hash": h, "filename": filename, "content_type": content_type,
            "content_base64": content_base64, "size_bytes": len(raw), "agent_id": agent_id,
        }
        return {"artifact_id": f"art-{h[:8]}", "content_hash": h, "filename": filename, "content_type": content_type, "size_bytes": len(raw)}

    def artifact_get(self, content_hash: str, agent_id: str = "handover", **kw: Any) -> dict[str, Any]:
        self._record("artifact_get", {"content_hash": content_hash})
        if content_hash not in self.artifacts:
            raise MekoError("ARTIFACT_NOT_FOUND")
        return dict(self.artifacts[content_hash])

    # -- misc tools --------------------------------------------------------
    def call_tool(self, name: str, arguments: Optional[dict[str, Any]] = None) -> Any:
        args = dict(arguments or {})
        if name == "track_token_usage":
            self.token_usage.append(args)
            return {"recorded": True, **args}
        if name == "context_search":
            return self.context_search(**args)
        if name == "memory_add":
            return self.memory_add(**args)
        if name == "memory_promote":
            return self.memory_promote(**args)
        if name == "memory_search":
            return self.memory_search(**args)
        if name == "conversation_add_message":
            return self.conversation_add_message(**args)
        if name == "artifact_put":
            return self.artifact_put(**args)
        if name == "artifact_get":
            return self.artifact_get(**args)
        if name.startswith("selflearning_"):
            if not self.selflearning_enabled:
                raise MekoError(f'unknown tool "{name}"')
            return {"detail": "self-learning stub", **args}
        raise MekoError(f'unknown tool "{name}"')


def _best_snippet(text: str, query_tokens: set[str], max_len: int = 420) -> str:
    """Pick the window of the document with the most query-token overlap."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    best, best_hits = "", -1
    for ln in lines:
        if ln.startswith("#") or ln.startswith(">"):
            continue
        hits = len(query_tokens & _tokens(ln))
        if hits > best_hits:
            best, best_hits = ln, hits
    if len(best) > max_len:
        best = best[:max_len] + "…"
    return best
