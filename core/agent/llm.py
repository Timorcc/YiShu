"""LLM 客户端：glm-4.6 chat completions + tool calling（阶段3 · 模块1）。

设计文档：docs/模块设计/11-LLM客户端tool-calling.md。
前置侦察（2026-12-26 glm-4.6 实测）确定的三个协议事实，全部落进实现：
1. tool_calls[].function.arguments 是**字符串化 JSON**——需二次解析，
   模型偶尔产出非法 JSON，解析失败保留原文（raw_arguments）供上层
   回传重试，绝不崩；
2. call_id 贯穿请求与响应：assistant.tool_calls[].id 与 tool 结果的
   tool_call_id 一一对应，序列化必须原样保留；
3. finish_reason 是循环控制信号（ReAct 用）："stop"收尾 /
   "tool_calls"还有工具要调 / "length"被 max_tokens 截断（显式暴露，
   静默截断的断卦输出是幻觉来源）。

手写 httpx（不引 SDK/框架）：OpenAI 兼容协议裸写一遍，之后看任何
agent 框架的 tool-calling 封装都不再是黑盒。
"""

import json
from typing import Protocol

import httpx
from pydantic import BaseModel, Field


class LLMError(RuntimeError):
    """LLM 调用失败（网络/鉴权/限流统一抛这里，上层只认这一种异常）。"""


# ---------------------------------------------------------------- 消息模型


class ToolCall(BaseModel):
    """模型发起的一次工具调用（assistant 消息内）。"""

    id: str  # call_id：贯穿请求与响应，回传 tool 结果时引用
    name: str
    arguments: dict = Field(default_factory=dict)  # 已解析的参数
    raw_arguments: str = ""  # 原始字符串（解析失败时上层可回传模型重试）


class ToolSpec(BaseModel):
    """工具声明（OpenAI function 格式）。parameters 是 JSON Schema dict。"""

    name: str
    description: str
    parameters: dict = Field(default_factory=dict)

    def to_openai(self) -> dict:
        return {"type": "function", "function": self.model_dump()}


class ToolResult(BaseModel):
    """工具执行结果（tool 角色）。content 建议为 JSON 字符串。"""

    tool_call_id: str
    content: str


class ChatMessage(BaseModel):
    """对话消息：序列化细节（tool_calls 摆放/tool_call_id 位置）收在
    to_openai() 里，调用方不碰 dict 拼装。"""

    role: str  # user / assistant / tool
    content: str = ""
    tool_calls: list[ToolCall] | None = None  # 仅 assistant
    tool_call_id: str | None = None  # 仅 tool

    def to_openai(self) -> dict:
        d: dict = {"role": self.role, "content": self.content or ""}
        if self.tool_calls:
            # OpenAI 兼容格式：arguments 必须是字符串（哪怕空对象）
            d["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": tc.raw_arguments or json.dumps(tc.arguments, ensure_ascii=False)},
                }
                for tc in self.tool_calls
            ]
        if self.tool_call_id is not None:
            d["tool_call_id"] = self.tool_call_id
        # 空 content + tool_calls 是合法形态（模型先调工具再说话）；
        # 但 OpenAI 协议要求 content 字段存在——上面 or "" 已保证
        return d


class LLMResponse(BaseModel):
    """单次调用结果。usage 为 trace 留痕（架构原则 3 的数据起点）。"""

    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    finish_reason: str = "stop"  # stop / tool_calls / length
    usage: dict = Field(default_factory=dict)  # {"prompt_tokens":…, "completion_tokens":…, "total_tokens":…}


# ---------------------------------------------------------------- 协议


class LLMClient(Protocol):
    """LLM 接口：阶段4+ 换模型/接流式时实现同一协议，react.py 零改动。"""

    def chat(self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None, *, temperature: float = 0.3, timeout: float | None = None) -> LLMResponse: ...


class GlmClient:
    """glm-4.6（智谱 v4 OpenAI 兼容端点），手写 httpx 客户端。"""

    def __init__(self, api_key: str, base_url: str, model: str, http_client: httpx.Client | None = None, timeout: float = 120.0) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._http = http_client or httpx.Client(timeout=timeout)

    def chat(self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None, *, temperature: float = 0.3, timeout: float | None = None) -> LLMResponse:
        """timeout：单次覆盖默认超时（P-011：方法论长推理 120s 不够，
        Skill 的 llm 节点传更大值；不传用客户端默认）。"""
        payload: dict = {
            "model": self._model,
            "messages": [m.to_openai() for m in messages],
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = [t.to_openai() for t in tools]
            payload["tool_choice"] = "auto"
        try:
            resp = self._http.post(f"{self._base_url}/chat/completions", json=payload, headers=self._headers(), timeout=timeout)
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM 请求失败：{exc}") from exc
        if resp.status_code != 200:
            raise LLMError(f"LLM 返回 {resp.status_code}：{resp.text[:200]}")
        data = resp.json()
        choice = data["choices"][0]
        msg = choice["message"]
        tool_calls = self._parse_tool_calls(msg.get("tool_calls") or [])
        return LLMResponse(
            content=msg.get("content") or "",
            tool_calls=tool_calls,
            finish_reason=choice.get("finish_reason", "stop"),
            usage=data.get("usage") or {},
        )

    @staticmethod
    def _parse_tool_calls(raw: list[dict]) -> list[ToolCall]:
        """解析协议事实①：arguments 是字符串化 JSON；非法 JSON 保留原文。"""
        out: list[ToolCall] = []
        for item in raw:
            fn = item.get("function", {})
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args)
                if not isinstance(args, dict):
                    args = {"_value": args}  # 极少数模型会返回非对象——包一层不丢数据
            except json.JSONDecodeError:
                args = {}  # 非法 JSON：arguments 留空，raw_arguments 供重试
            out.append(ToolCall(id=item.get("id", ""), name=fn.get("name", ""), arguments=args, raw_arguments=raw_args))
        return out

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}


def build_llm(settings, http_client: httpx.Client | None = None) -> GlmClient:
    """配置 → 构造（与 build_embedder/build_vector_store 同款工厂模式）。"""
    return GlmClient(
        api_key=settings.zhipu_api_key,
        base_url=settings.zhipu_base_url,
        model=settings.chat_model,
        http_client=http_client,
    )
