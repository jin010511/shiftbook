"""Seed the Mirae Cafe synthetic context into a Meko datapack.

Recommended against the open-source local Meko server (unlimited, no quota).
Meko Cloud Free is a one-time allowance — only run the small `--smoke` part.

Usage (after `meko start` and `export MEKO_DATAPACK_ID=...`):
    python -m backend.seed_meko --meko local --kb --memories
    python -m backend.seed_meko --meko local --full

Steps (concept §5-4):
  1. Postgres facts  — see data/mirae_cafe_schema.sql + mirae_cafe_seed.sql
  2. KB documents    — knowledgebase_upload_document -> multipart POST -> status
  3. memories        — memory_add x20 -> memory_promote x12
  4. past handoff artifacts (optional, --handoffs)
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import mimetypes
import os
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Optional

from .agents.handover import HandoverAgent
from .meko_mcp import MekoError, from_env
from .store import JsonStore

APP_DIR = Path(__file__).resolve().parents[1]


def encode_multipart(
    fields: dict[str, str], file_field: str, filename: str, content: bytes, content_type: str
) -> tuple[bytes, str]:
    """S3/Meko style presigned POST: fields first, file part last."""
    boundary = "----Shiftbook" + uuid.uuid4().hex
    parts: list[bytes] = []
    for key, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{filename}\"\r\n"
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def upload_kb_document(
    meko: Any,
    path: str | Path,
    conversation_id: str,
    agent_id: str = "manager",
    poll_seconds: float = 1.0,
    max_polls: int = 60,
) -> dict[str, Any]:
    """Upload one knowledge-base document using the 3-step Meko flow."""
    p = Path(path)
    content = p.read_bytes()
    content_hash = hashlib.sha256(content).hexdigest()
    args = {
        "filename": p.name,
        "size": len(content),
        "content_hash": content_hash,
        "content_head_base64": base64.b64encode(content[:3072]).decode("ascii"),
        "conversation_id": conversation_id,
        "agent_id": agent_id,
    }
    up = meko.call_tool("knowledgebase_upload_document", args)
    if up.get("already_uploaded"):
        return {"filename": p.name, "already_uploaded": True, "state": "completed", "key": up.get("key")}

    url = up.get("url")
    fields = up.get("fields") or {}
    ctype = mimetypes.guess_type(p.name)[0] or "text/markdown"
    body, multipart_ctype = encode_multipart(fields, "file", p.name, content, ctype)
    req = urllib.request.Request(
        url, data=body, method="POST", headers={"Content-Type": multipart_ctype}
    )  # no Authorization header — the presigned link is the ticket
    with urllib.request.urlopen(req, timeout=60) as resp:
        upload_status = resp.status

    key = up.get("key")
    state, message = "unknown", ""
    for _ in range(max_polls):
        st = meko.call_tool(
            "knowledgebase_document_status",
            {"document_key": key, "conversation_id": conversation_id},
        )
        state = st.get("state", "unknown") if isinstance(st, dict) else "unknown"
        message = st.get("message", "") if isinstance(st, dict) else ""
        if state in ("completed", "failed", "abandoned", "oversized"):
            break
        time.sleep(poll_seconds)
    return {
        "filename": p.name,
        "already_uploaded": False,
        "upload_http": upload_status,
        "state": state,
        "message": message,
        "key": key,
    }


def seed_kb(meko: Any, conversation_id: str, agent_id: str = "manager") -> list[dict[str, Any]]:
    results = []
    for path in sorted((APP_DIR / "kb").glob("*.md")):
        try:
            results.append(upload_kb_document(meko, path, conversation_id, agent_id))
        except Exception as exc:  # keep going, report per file
            results.append({"filename": path.name, "state": "error", "error": str(exc)[:300]})
    return results


def seed_memories(
    meko: Any,
    conversation_id: str,
    promote: bool = True,
    memories_file: Optional[Path] = None,
) -> dict[str, Any]:
    doc = json.loads((memories_file or (APP_DIR / "memories" / "memories.json")).read_text(encoding="utf-8"))
    added, errors = [], []
    for m in doc["memories"]:
        meta = {
            "seed_id": m["id"],
            "author": m["author_employee_id"],
            "date": m["created_on"],
            "claim_type": m["claim_type"],
            "status": m["status"],
            "tags": m.get("tags", []),
        }
        try:
            res = meko.memory_add(
                m["text"], agent_id="scribe", conversation_id=conversation_id, metadata=json.dumps(meta)
            )
            mid = _memory_id(res)
            added.append({"seed_id": m["id"], "memory_id": mid, "status": m["status"]})
        except Exception as exc:
            errors.append({"seed_id": m["id"], "error": str(exc)[:300]})
    promoted = 0
    if promote:
        ids_by_seed = {a["seed_id"]: a["memory_id"] for a in added if a.get("memory_id")}
        for m in doc["memories"]:
            if m["status"] != "promoted":
                continue
            mid = ids_by_seed.get(m["id"])
            if not mid:
                continue
            try:
                meko.memory_promote([mid], agent_id="manager", conversation_id=conversation_id)
                promoted += 1
            except Exception as exc:
                errors.append({"seed_id": m["id"], "promote_error": str(exc)[:300]})
    return {"added": added, "added_count": len(added), "promoted_count": promoted, "errors": errors}


def seed_handoffs(meko: Any, store: JsonStore, conversation_id: str) -> list[dict[str, Any]]:
    agent = HandoverAgent(meko, store)
    out = []
    for shift_id in ("SH-021-CLOSE", "SH-020-CLOSE", "SH-019-CLOSE"):
        try:
            res = agent.build_brief(shift_id, conversation_id)
            out.append({"shift_id": shift_id, "filename": res["filename"], "content_hash": res["content_hash"]})
        except Exception as exc:
            out.append({"shift_id": shift_id, "error": str(exc)[:300]})
    return out


def _memory_id(result: Any) -> str:
    if isinstance(result, dict):
        items = result.get("results") or result.get("memories") or []
        if isinstance(items, list) and items and isinstance(items[0], dict):
            return str(items[0].get("id", ""))
        for key in ("id", "memory_id"):
            if result.get(key):
                return str(result[key])
    return ""


def seed_all(meko: Any, store: JsonStore, mode: str = "local") -> dict[str, Any]:
    conv = meko.open_conversation("Shiftbook seed — Mirae Cafe (synthetic)", "manager", session_id="shiftbook-seed")
    out: dict[str, Any] = {"conversation_id": conv, "mode": mode}
    out["kb"] = seed_kb(meko, conv)
    out["memories"] = seed_memories(meko, conv)
    if mode == "local":
        out["handoffs"] = seed_handoffs(meko, store, conv)
    return out


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="backend.seed_meko")
    ap.add_argument("--meko", choices=["local", "cloud"], default="local")
    ap.add_argument("--kb", action="store_true")
    ap.add_argument("--memories", action="store_true")
    ap.add_argument("--handoffs", action="store_true")
    ap.add_argument("--full", action="store_true")
    args = ap.parse_args(argv)

    meko = from_env(args.meko)
    store = JsonStore.load()
    if args.full:
        result = seed_all(meko, store, args.meko)
    else:
        conv = meko.open_conversation("Shiftbook seed — Mirae Cafe (synthetic)", "manager", session_id="shiftbook-seed")
        result = {"conversation_id": conv}
        if args.kb:
            result["kb"] = seed_kb(meko, conv)
        if args.memories:
            result["memories"] = seed_memories(meko, conv)
        if args.handoffs:
            result["handoffs"] = seed_handoffs(meko, store, conv)
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
