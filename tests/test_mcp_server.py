"""MCP server 协议测试：handle_request 纯函数 + serve 内存流（不 spawn）。"""

import io
import json

from scripts.mcp_server import handle_request, serve


class FakeRegistry:
    """复用阶段3 的假注册表形态。"""

    def __init__(self) -> None:
        self.calls = []

    @property
    def names(self):
        return ["get_day_ganzhi", "search_corpus"]

    def specs(self):
        from core.agent.llm import ToolSpec

        return [
            ToolSpec(name="get_day_ganzhi", description="取干支", parameters={"type": "object", "properties": {}}),
            ToolSpec(name="search_corpus", description="检索", parameters={"type": "object", "properties": {"query": {"type": "string"}}}),
        ]

    def execute(self, name, args):
        self.calls.append((name, args))
        if name == "get_day_ganzhi":
            return json.dumps({"day_ganzhi": "甲戌"}, ensure_ascii=False)
        return json.dumps({"results": [{"citation": "《增删卜易》·卷之三·求财章第六十八", "text": "…"}]}, ensure_ascii=False)


def rpc(method, params=None, req_id=1) -> dict:
    req = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        req["params"] = params
    return req


def test_initialize_handshake():
    resp = handle_request(rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}}), FakeRegistry())
    assert resp["id"] == 1
    assert resp["result"]["serverInfo"]["name"] == "yishu"
    assert resp["result"]["protocolVersion"] == "2024-11-05"


def test_tools_list_schema():
    resp = handle_request(rpc("tools/list"), FakeRegistry())
    tools = resp["result"]["tools"]
    assert {t["name"] for t in tools} == {"get_day_ganzhi", "search_corpus"}
    assert tools[0]["inputSchema"] == {"type": "object", "properties": {}}


def test_tools_call_routes_to_registry():
    reg = FakeRegistry()
    resp = handle_request(rpc("tools/call", {"name": "search_corpus", "arguments": {"query": "求财"}}), reg)
    assert reg.calls == [("search_corpus", {"query": "求财"})]
    content = resp["result"]["content"]
    assert content[0]["type"] == "text"
    assert "求财章第六十八" in content[0]["text"]


def test_unknown_tool_method_not_found():
    resp = handle_request(rpc("tools/call", {"name": "不存在"}), FakeRegistry())
    assert resp["error"]["code"] == -32601


def test_missing_tool_name_invalid_params():
    resp = handle_request(rpc("tools/call", {}), FakeRegistry())
    assert resp["error"]["code"] == -32602


def test_unknown_method_error():
    resp = handle_request(rpc("resources/list"), FakeRegistry())
    assert resp["error"]["code"] == -32601


def test_notification_no_reply():
    """无 id 的 notification（如 initialized）→ None，调用方跳过。"""
    assert handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}, FakeRegistry()) is None


def test_serve_stream_roundtrip():
    """serve 进程壳：多行请求 → 逐行响应；坏 JSON → parse error。"""
    reg = FakeRegistry()
    lines = [
        json.dumps(rpc("initialize", req_id=1), ensure_ascii=False),
        "not-json",
        json.dumps(rpc("tools/call", {"name": "get_day_ganzhi", "arguments": {}}, req_id=2), ensure_ascii=False),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}, ensure_ascii=False),  # 不回
    ]
    out = io.StringIO()
    serve(reg, stream_in=io.StringIO("\n".join(lines) + "\n"), stream_out=out)
    responses = [json.loads(x) for x in out.getvalue().strip().splitlines()]
    assert len(responses) == 3  # initialized 无响应
    assert responses[0]["result"]["serverInfo"]["name"] == "yishu"
    assert responses[1]["error"]["code"] == -32700
    assert "甲戌" in responses[2]["result"]["content"][0]["text"]
