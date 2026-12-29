"""Agent 链路自检：真实 glm-4.6 + 最小工具闭环（阶段3 · 模块1 验收）。

场景：内置一个工具 get_day_ganzhi（调用六爻 ganzhi.py 的纯函数），
让模型自主决定调用它回答日期干支——手写客户端在真实 tool-calling
协议下的端到端验证（对应设计文档的前置侦察复现）。

用法：
    uv run python scripts/smoke_agent.py [YYYY-MM-DD]
"""
import json
import sys
from datetime import date

from core.agent.llm import ChatMessage, LLMClient, ToolSpec
from core.config import get_settings
from core.divination.liuyao import ganzhi as gz

# 工具声明（JSON Schema 即模型的"工具说明书"）
GET_DAY_GANZHI = ToolSpec(
    name="get_day_ganzhi",
    description="获取指定公历日期的日干支与旬空（六爻排盘的日辰依据）。",
    parameters={
        "type": "object",
        "properties": {"date": {"type": "string", "description": "公历日期，格式 YYYY-MM-DD"}},
        "required": ["date"],
    },
)


def run_tool(name: str, arguments: dict) -> str:
    """工具执行（本 demo 只有一个工具，直接映射；tools.py 注册表下模块做）。"""
    if name != "get_day_ganzhi":
        return json.dumps({"error": f"未知工具: {name}"}, ensure_ascii=False)
    try:
        d = date.fromisoformat(arguments["date"])
    except (KeyError, ValueError) as exc:
        return json.dumps({"error": f"参数无效: {exc}"}, ensure_ascii=False)
    return json.dumps(
        {"date": str(d), "day_ganzhi": gz.day_ganzhi(d), "xun_void": list(gz.xun_void_from_day(gz.day_ganzhi(d)))},
        ensure_ascii=False,
    )


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else "2026-12-26"
    settings = get_settings()
    if not settings.zhipu_api_key:
        print("✗ 未配置 ZHIPU_API_KEY")
        raise SystemExit(1)
    # build_llm 工厂（真实 httpx；离线测试在 test_llm 里用 MockTransport 覆盖）
    from core.agent.llm import build_llm

    client: LLMClient = build_llm(settings)
    print(f"· 模型 {settings.chat_model} · 目标日期 {target}")

    # --- 轮 1：用户提问，模型应自主发起工具调用 ---
    messages = [ChatMessage(role="user", content=f"请查 {target} 的日干支和旬空，并解释该日属于哪一旬。")]
    resp = client.chat(messages, tools=[GET_DAY_GANZHI])
    print(f"[轮1] finish_reason={resp.finish_reason}")
    if not resp.tool_calls:
        print(f"  模型直接回答（未调工具）：{resp.content[:80]}")
        return

    # --- 模拟"执行工具"：回填 assistant(tool_calls) + tool 结果 ---
    calls = resp.tool_calls
    messages.append(ChatMessage(role="assistant", content=resp.content, tool_calls=calls))
    for tc in calls:
        print(f"[工具] {tc.name}({tc.arguments})")
        result = run_tool(tc.name, tc.arguments)
        print(f"[结果] {result}")
        messages.append(ChatMessage(role="tool", tool_call_id=tc.id, content=result))

    # --- 轮 2：工具结果回喂，模型应正确收尾 ---
    resp2 = client.chat(messages, tools=[GET_DAY_GANZHI])
    print(f"[轮2] finish_reason={resp2.finish_reason} · tokens {resp2.usage.get('total_tokens')}")
    print("模型回答：")
    print(resp2.content)
    if resp2.finish_reason == "stop" and resp2.content:
        print("✓ 端到端闭环正常（协议三事实在真实链路复现）")


if __name__ == "__main__":
    main()
