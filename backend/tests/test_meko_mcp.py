"""Meko MCP client protocol tests against a local stub server."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend import meko_mcp
from backend.meko_mcp import MekoClient, MekoConfig, MekoError, _decode_result, from_env


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output quiet
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        self.server.requests.append({
            "body": body,
            "authorization": self.headers.get("Authorization"),
            "session": self.headers.get("Mcp-Session-Id"),
            "user_agent": self.headers.get("User-Agent"),
        })
        method = body.get("method")
        if method == "initialize":
            result = {
                "protocolVersion": "2025-03-26",
                "serverInfo": {"name": "Stub Meko", "version": "0.0.1"},
                "capabilities": {},
            }
            self._send_sse({"jsonrpc": "2.0", "id": body["id"], "result": result}, session="session-abc")
        elif method == "notifications/initialized":
            self.send_response(202)
            self.end_headers()
        elif method == "tools/list":
            self._send_json({"jsonrpc": "2.0", "id": body["id"], "result": {"tools": [
                {"name": "context_search", "description": "search", "inputSchema": {"type": "object"}},
                {"name": "memory_add", "description": "add", "inputSchema": {"type": "object"}},
            ]}})
        elif method == "tools/call":
            name = body["params"]["name"]
            if name == "context_search":
                payload = {
                    "results": {
                        "knowledge_base": [], "memory": [],
                        "conversation": {"hits": [], "thread": []},
                    },
                    "match_quality": {"band": "Low"},
                }
                # Meko wraps the payload as {"result": "<json string>"} inside content[0].text
                text = json.dumps({"result": json.dumps(payload)})
                self._send_json({"jsonrpc": "2.0", "id": body["id"], "result": {
                    "content": [{"type": "text", "text": text}], "isError": False,
                }})
            elif name == "is_error":
                text = json.dumps({"error": "conversation_id_required", "detail": "Pass conversation_id."})
                self._send_json({"jsonrpc": "2.0", "id": body["id"], "result": {
                    "content": [{"type": "text", "text": text}], "isError": True,
                }})
            else:
                self._send_json({"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32602, "message": f"Unknown tool: {name}"}})
        else:
            self._send_json({"jsonrpc": "2.0", "id": body.get("id"), "error": {"code": -32601, "message": "Method not found"}})

    def _send_json(self, payload):
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_sse(self, payload, session=None):
        data = ("event: message\ndata: " + json.dumps(payload) + "\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        if session:
            self.send_header("Mcp-Session-Id", session)
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def stub():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.requests = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _client(server, **kw):
    host, port = server.server_address
    cfg = MekoConfig(mode="cloud", url=f"http://{host}:{port}/mcp", api_key="test-token-placeholder", **kw)
    return MekoClient(cfg)


def test_initialize_captures_session_and_sends_headers(stub):
    client = _client(stub)
    init = client.initialize()
    assert init["result"]["serverInfo"]["name"] == "Stub Meko"
    assert client._session_id == "session-abc"
    assert stub.requests[0]["authorization"] == "Bearer test-token-placeholder"
    assert stub.requests[0]["user_agent"].startswith("Shiftbook-MCP-Client")
    # notification is the second call, without an id
    assert stub.requests[1]["body"]["method"] == "notifications/initialized"
    assert "id" not in stub.requests[1]["body"]


def test_list_tools_with_session(stub):
    client = _client(stub)
    tools = client.list_tools()
    assert [t["name"] for t in tools] == ["context_search", "memory_add"]
    session_request = stub.requests[-1]
    assert session_request["session"] == "session-abc"


def test_call_tool_decodes_double_wrapped_result(stub):
    client = _client(stub, datapack_id="dp-123")
    result = client.context_search("hello", agent_id="recall", conversation_id="conv-1")
    assert result["results"]["memory"] == []
    assert result["match_quality"]["band"] == "Low"
    sent = stub.requests[-1]["body"]["params"]
    assert sent["name"] == "context_search"
    assert sent["arguments"]["datapack_id"] == "dp-123"
    assert sent["arguments"]["conversation_id"] == "conv-1"
    assert sent["arguments"]["agent_id"] == "recall"


def test_call_tool_raises_on_is_error(stub):
    client = _client(stub)
    with pytest.raises(MekoError) as exc:
        client.call_tool("is_error", {})
    assert "conversation_id_required" in str(exc.value)


def test_call_tool_raises_on_jsonrpc_error(stub):
    client = _client(stub)
    with pytest.raises(MekoError) as exc:
        client.call_tool("unknown_tool", {})
    assert "Unknown tool" in str(exc.value)


def test_decode_result_plain_text_and_structured():
    assert _decode_result({"content": [{"type": "text", "text": "plain text"}]}) == "plain text"
    assert _decode_result({"structuredContent": {"a": 1}}) == {"a": 1}
    assert _decode_result({"content": [{"type": "text", "text": json.dumps({"result": json.dumps({"x": 2})})}]}) == {"x": 2}


def test_from_env_chooses_token_by_mode(monkeypatch):
    monkeypatch.setenv("MEKO_API_KEY", "cloud-token")
    monkeypatch.setenv("MEKO_LOCAL_TOKEN", "local-token")
    monkeypatch.delenv("MEKO_DATAPACK_ID", raising=False)
    cloud = from_env("cloud")
    assert cloud.config.api_key == "cloud-token"
    assert cloud.config.url == meko_mcp.DEFAULT_CLOUD_URL
    local = from_env("local")
    assert local.config.api_key == "local-token"
    assert local.config.url == meko_mcp.DEFAULT_LOCAL_URL
