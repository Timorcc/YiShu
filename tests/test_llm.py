"""LLM 客户端离线测试：httpx.MockTransport（与 test_embeddings.py 同款手法，
项目内第三处复用）——协议解析/兜底/序列化/错误路径全覆盖，不打真实 API。
"""

import json

import httpx
import pytest

from core.agent.llm import (
    ChatMessage,
    GlmClient,
    LLMError,
    ToolCall,
    ToolResult,
    ToolSpec,
    build_llm,
)
from core.config import Settings


def make_client(handler) -> GlmClient:
    return GlmClient(
        api_key="test-key",
        base_url="https://open.bigmodel.cn/api/paas/v4/",
        model="glm-4.6",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def ok_response(content="", tool_calls=None, finish="stop", usage=None):
    """构造 OpenAI 兼容响应体。"""
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


TOOL_CALL_RAW = {
    "id": "call_123",
    "type": "function",
    "function": {"name": "get_day_ganzhi", "arguments": "{\"date\": \"2026-12-26\"}"},
}


# ---------------------------------------------------------------- 正常对话


def test_plain_chat_roundtrip():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=ok_response(content="日干支是甲戌。"))

    client = make_client(handler)
    resp = client.chat([ChatMessage(role="user", content="2026-12-26 的日干支？")])
    assert resp.content == "日干支是甲戌。"
    assert resp.finish_reason == "stop"
    assert resp.usage["total_tokens"] == 15
    # 请求体：model 透传、temperature 默认 0.3
    assert bodies[0]["model"] == "glm-4.6"
    assert bodies[0]["temperature"] == 0.3
    assert bodies[0]["messages"][0]["content"] == "2026-12-26 的日干支？"


def test_tools_serialized_only_when_given():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=ok_response())

    spec = ToolSpec(name="get_day_ganzhi", description="取日干支", parameters={"type": "object", "properties": {"date": {"type": "string"}}})
    make_client(handler).chat([ChatMessage(role="user", content="查")], tools=[spec])
    assert bodies[0]["tools"][0]["function"]["name"] == "get_day_ganzhi"
    assert bodies[0]["tool_choice"] == "auto"
    # 不给 tools：请求体无 tools 字段
    make_client(handler).chat([ChatMessage(role="user", content="查")])
    assert "tools" not in bodies[1]


# ---------------------------------------------------------------- 协议三事实


def test_tool_calls_parsed_stringified_arguments():
    """协议事实①：arguments 是字符串化 JSON → 解析成 dict。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ok_response(tool_calls=[TOOL_CALL_RAW], finish="tool_calls"))

    resp = make_client(handler).chat([ChatMessage(role="user", content="查")], tools=[])
    assert resp.finish_reason == "tool_calls"
    tc = resp.tool_calls[0]
    assert tc.id == "call_123"
    assert tc.name == "get_day_ganzhi"
    assert tc.arguments == {"date": "2026-12-26"}  # 已解析
    assert tc.raw_arguments == "{\"date\": \"2026-12-26\"}"


def test_invalid_json_arguments_fallback():
    """协议事实①兜底：非法 JSON 不崩，arguments 空 + raw 保留供重试。"""
    bad = {"id": "call_9", "type": "function", "function": {"name": "cast", "arguments": "{oops"}}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ok_response(tool_calls=[bad], finish="tool_calls"))

    resp = make_client(handler).chat([ChatMessage(role="user", content="x")], tools=[])
    tc = resp.tool_calls[0]
    assert tc.arguments == {}
    assert tc.raw_arguments == "{oops"  # 原文保留


def test_call_id_roundtrip_serialization():
    """协议事实②：call_id 贯穿——assistant(tool_calls) 消息序列化保留 id；
    tool 结果消息带 tool_call_id。"""
    msgs = [
        ChatMessage(role="user", content="查"),
        ChatMessage(role="assistant", content="", tool_calls=[ToolCall(id="call_123", name="get_day_ganzhi", arguments={"date": "2026-12-26"})]),
        ChatMessage(role="tool", content='{"day_ganzhi": "甲戌"}', tool_call_id="call_123"),
    ]
    d2 = msgs[1].to_openai()
    assert d2["tool_calls"][0]["id"] == "call_123"
    assert d2["tool_calls"][0]["function"]["arguments"] == '{"date": "2026-12-26"}'  # 协议要求字符串
    d3 = msgs[2].to_openai()
    assert d3["role"] == "tool" and d3["tool_call_id"] == "call_123"


def test_finish_reason_length_exposed():
    """协议事实③：length（截断）显式暴露，不做静默截断。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=ok_response(content="半截", finish="length"))

    resp = make_client(handler).chat([ChatMessage(role="user", content="x")])
    assert resp.finish_reason == "length"


# ---------------------------------------------------------------- 错误路径


def test_http_error_raises_llm_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    with pytest.raises(LLMError):
        make_client(handler).chat([ChatMessage(role="user", content="x")])


def test_network_error_raises_llm_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    with pytest.raises(LLMError):
        make_client(handler).chat([ChatMessage(role="user", content="x")])


def test_build_llm_wires_settings():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=ok_response())

    settings = Settings(zhipu_api_key="k9", chat_model="glm-4.6")
    client = build_llm(settings, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    client.chat([ChatMessage(role="user", content="hi")], temperature=0.7)
    assert bodies[0]["model"] == "glm-4.6"
    assert bodies[0]["temperature"] == 0.7


def test_tool_result_model():
    tr = ToolResult(tool_call_id="c1", content='{"ok": true}')
    assert tr.tool_call_id == "c1"
