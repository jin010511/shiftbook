"""Minimal Meko MCP client (Streamable HTTP, JSON-RPC 2.0).

Works against Meko Cloud (https://mcp.mekodata.ai/mcp) and a local
open-source Meko server (http://127.0.0.1:7777/mcp).

The API key is read from the environment variable MEKO_API_KEY (populated by
the vault named secret in shell commands) and never logged.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Optional

DEFAULT_CLOUD_URL = "https://mcp.mekodata.ai/mcp"
DEFAULT_LOCAL_URL = "http://127.0.0.1:7777/mcp"
MCP_PROTOCOL_VERSION = "2025-03-26"
USER_AGENT = "Shiftbook-MCP-Client/0.1 (ContextCon 2027)"


class MekoError(RuntimeError):
    """Raised when the Meko MCP server returns a JSON-RPC error."""

    def __init__(self, message: str, code: Optional[int] = None, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data


@dataclass
class MekoConfig:
    mode: str = "cloud"  # "cloud" | "local"
    url: Optional[str] = None
    api_key: Optional[str] = None
    datapack_id: Optional[str] = None
    timeout: float = 60.0


@dataclass
class MekoClient:
    """Tiny synchronous JSON-RPC client for the Meko MCP endpoint."""

    config: MekoConfig = field(default_factory=MekoConfig)

    def __post_init__(self) -> None:
        if self.config.url is None:
            self.config.url = (
                DEFAULT_CLOUD_URL if self.config.mode == "cloud" else DEFAULT_LOCAL_URL
            )
        if self.config.api_key is None and self.config.mode == "cloud":
            self.config.api_key = os.environ.get("MEKO_API_KEY")
        self._session_id: Optional[str] = None
        self._next_id = 1
        self._lock = threading.Lock()
        self._initialized = False

    # -- transport ---------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": USER_AGENT,
        }
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        if MCP_PROTOCOL_VERSION:
            headers["MCP-Protocol-Version"] = MCP_PROTOCOL_VERSION
        return headers

    @staticmethod
    def _parse_body(content_type: str, raw: bytes) -> dict[str, Any]:
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            return {}
        if "text/event-stream" in content_type:
            # Server-Sent Events: pick the last `data:` line (final JSON-RPC payload).
            payload = None
            for line in text.splitlines():
                line = line.strip()
                if line.startswith("data:"):
                    candidate = line[5:].strip()
                    if candidate and candidate != "[DONE]":
                        payload = candidate
            if payload is None:
                return {}
            return json.loads(payload)
        return json.loads(text)

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.config.url, data=data, headers=self._headers(), method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout) as resp:
                session = resp.headers.get("Mcp-Session-Id") or resp.headers.get(
                    "mcp-session-id"
                )
                if session:
                    self._session_id = session
                raw = resp.read()
                return self._parse_body(resp.headers.get("Content-Type", ""), raw)
        except urllib.error.HTTPError as exc:  # pragma: no cover - network
            detail = exc.read().decode("utf-8", errors="replace")[:800]
            raise MekoError(f"HTTP {exc.code} from Meko MCP: {detail}", code=exc.code) from exc
        except urllib.error.URLError as exc:  # pragma: no cover - network
            raise MekoError(f"Cannot reach Meko MCP at {self.config.url}: {exc.reason}") from exc

    # -- protocol ----------------------------------------------------------
    def initialize(self) -> dict[str, Any]:
        with self._lock:
            if self._initialized:
                return {"already_initialized": True}
            body = {
                "jsonrpc": "2.0",
                "id": self._next_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "shiftbook", "version": "0.1.0"},
                },
            }
            self._next_id += 1
            result = self._post(body)
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
            self._initialized = True
            return result

    def list_tools(self) -> list[dict[str, Any]]:
        self.initialize()
        with self._lock:
            body = {
                "jsonrpc": "2.0",
                "id": self._next_id,
                "method": "tools/list",
                "params": {},
            }
            self._next_id += 1
            response = self._post(body)
        return response.get("result", {}).get("tools", [])

    def call_tool(self, name: str, arguments: Optional[dict[str, Any]] = None) -> Any:
        """Call an MCP tool and return the decoded result payload.

        Meko returns MCP ``content`` blocks (usually one text block holding JSON
        or plain text). We decode JSON when possible.
        """
        self.initialize()
        args = dict(arguments or {})
        if self.config.datapack_id and "datapack_id" not in args:
            args["datapack_id"] = self.config.datapack_id
        with self._lock:
            body = {
                "jsonrpc": "2.0",
                "id": self._next_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": args},
            }
            self._next_id += 1
            response = self._post(body)
        if "error" in response:
            err = response["error"]
            raise MekoError(err.get("message", "MCP error"), err.get("code"), err.get("data"))
        result = response.get("result", {})
        if result.get("isError"):
            text = _join_text(result)
            raise MekoError(f"Meko tool {name} returned an error: {text[:800]}")
        return _decode_result(result)

    # -- convenience: Shiftbook's 35-tool surface --------------------------
    def context_search(self, query: str, agent_id: str = "recall", **kw: Any) -> Any:
        return self.call_tool("context_search", {"query": query, "agent_id": agent_id, **kw})

    def memory_add(self, text: str, agent_id: str = "scribe", **kw: Any) -> Any:
        return self.call_tool("memory_add", {"text": text, "agent_id": agent_id, **kw})

    def memory_search(self, query: str, agent_id: str = "recall", **kw: Any) -> Any:
        return self.call_tool("memory_search", {"query": query, "agent_id": agent_id, **kw})

    def memory_promote(self, memory_ids: list[str], agent_id: str = "manager", **kw: Any) -> Any:
        return self.call_tool(
            "memory_promote", {"memory_ids": memory_ids, "agent_id": agent_id, **kw}
        )

    def knowledgebase_search(self, query: str, agent_id: str = "recall", **kw: Any) -> Any:
        return self.call_tool(
            "knowledgebase_search", {"query": query, "agent_id": agent_id, **kw}
        )

    def conversation_create(self, title: str, agent_id: str = "scribe", **kw: Any) -> Any:
        return self.call_tool("conversation_create", {"title": title, "agent_id": agent_id, **kw})

    def conversation_add_message(
        self, conversation_id: str, input: str, output: str, agent_id: str = "scribe", **kw: Any
    ) -> Any:
        return self.call_tool(
            "conversation_add_message",
            {
                "conversation_id": conversation_id,
                "input": input,
                "output": output,
                "agent_id": agent_id,
                **kw,
            },
        )

    def artifact_put(
        self,
        filename: str,
        content_base64: str,
        content_type: str = "text/markdown",
        agent_id: str = "handover",
        **kw: Any,
    ) -> Any:
        return self.call_tool(
            "artifact_put",
            {
                "filename": filename,
                "content_base64": content_base64,
                "content_type": content_type,
                "agent_id": agent_id,
                **kw,
            },
        )

    def artifact_get(self, content_hash: str, agent_id: str = "handover", **kw: Any) -> Any:
        return self.call_tool(
            "artifact_get", {"content_hash": content_hash, "agent_id": agent_id, **kw}
        )

    def open_conversation(
        self, title: str, agent_id: str, session_id: str = "", metadata: Optional[dict] = None
    ) -> str:
        """Create (or reconnect to) a stored conversation and return its id."""
        args: dict[str, Any] = {"title": title, "agent_id": agent_id}
        if session_id:
            args["session_id"] = session_id
        if metadata:
            args["metadata"] = json.dumps(metadata)
        result = self.call_tool("conversation_create", args)
        if isinstance(result, dict) and result.get("id"):
            return str(result["id"])
        if isinstance(result, dict) and result.get("conversation_id"):
            return str(result["conversation_id"])
        raise MekoError(f"conversation_create returned no id: {result!r}")

    def datapack_list(self) -> Any:
        return self.call_tool("datapack_list", {})

    def selflearning_status(self, **kw: Any) -> Any:
        return self.call_tool("selflearning_status", kw)

    def selflearning_shortfalls(self, todo_id: str, **kw: Any) -> Any:
        return self.call_tool("selflearning_shortfalls", {"todo_id": todo_id, **kw})

    def selflearning_verify(self, log_id: str, **kw: Any) -> Any:
        return self.call_tool("selflearning_verify", {"log_id": log_id, **kw})


def _join_text(result: dict[str, Any]) -> str:
    parts = []
    for block in result.get("content", []) or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "\n".join(parts)


def _decode_result(result: dict[str, Any]) -> Any:
    """Turn an MCP tool result into a Python object (JSON when possible).

    Meko Cloud/local wrap the payload as ``content[0].text = '{"result": "{...}"}'``
    (a JSON string inside a JSON object), so we unwrap that envelope.
    """
    data: Any = result.get("structuredContent")
    if data is None:
        text = _join_text(result)
        if not text:
            return result
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return text
    for _ in range(3):
        if isinstance(data, dict) and set(data.keys()) == {"result"} and isinstance(data["result"], str):
            try:
                data = json.loads(data["result"])
                continue
            except (json.JSONDecodeError, TypeError):
                return data["result"]
        break
    if isinstance(data, dict) and "error" in data and ("detail" in data or "message" in data):
        raise MekoError(
            f"{data.get('error')}: {data.get('detail') or data.get('message')}",
            data=data,
        )
    return data


def from_env(mode: Optional[str] = None) -> MekoClient:
    """Build a client from environment variables.

    MEKO_MODE=cloud|local, MEKO_MCP_URL overrides the endpoint,
    MEKO_DATAPACK_ID pins the datapack. Cloud reads MEKO_API_KEY and local
    reads MEKO_LOCAL_TOKEN (both are vault named secrets, never .env values).
    """
    mode = mode or os.environ.get("MEKO_MODE", "cloud")
    url = os.environ.get("MEKO_MCP_URL") or (
        DEFAULT_LOCAL_URL if mode == "local" else DEFAULT_CLOUD_URL
    )
    datapack_id = os.environ.get("MEKO_DATAPACK_ID") or None
    key = os.environ.get("MEKO_API_KEY") if mode == "cloud" else os.environ.get("MEKO_LOCAL_TOKEN")
    return MekoClient(MekoConfig(mode=mode, url=url, datapack_id=datapack_id, api_key=key))
