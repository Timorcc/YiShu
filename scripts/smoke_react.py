"""ReAct Agent 真实端到端自检（阶段3 · 预验收 demo）。

场景：用户只说一句话——"在线摇一卦问近期财运，引用原典断卦"，
Agent 应自主完成全链路：
  取时间 → 在线摇卦排盘 → 检索《增删卜易》求财相关原文 → 引用断卦

验收口径（阶段3 红线）：
- 回答含 search_corpus 给出的 citation（引用原文出处）；
- trace 文件实产出（架构原则 3）。

用法：
    uv run python scripts/smoke_react.py ["自定义问题"]
"""
import sys
from datetime import datetime
from pathlib import Path

from core.agent.react import build_agent
from core.config import get_settings


def main() -> None:
    settings = get_settings()
    if not settings.zhipu_api_key:
        print("✗ 未配置 ZHIPU_API_KEY")
        raise SystemExit(1)
    question = " ".join(sys.argv[1:]) or "请在线摇一卦，占问近期求财的吉凶趋势，断卦时引用《增删卜易》原文并标注出处。"

    agent = build_agent(settings)
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    trace_path = Path("data/traces") / f"smoke-{ts}.jsonl"

    print(f"· 模型 {settings.chat_model} · max_steps=8")
    print(f"· 问题：{question}")
    print(f"· trace → {trace_path}\n")
    run = agent.run(question, trace_path=trace_path)

    for step in run.steps:
        calls = step.llm_response.tool_calls
        if calls:
            actions = " → ".join(f"{tc.name}({tc.arguments})" for tc in calls)
            print(f"[步{step.step}] 调用工具：{actions}")
        else:
            print(f"[步{step.step}] 模型收尾（finish={step.llm_response.finish_reason}，tokens={step.llm_response.usage.get('total_tokens', '—')}）")
    print(f"\n{'=' * 60}\n【最终回答】\n{run.answer}\n{'=' * 60}")
    print(f"· 共 {len(run.steps)} 步 · 总耗时 {run.total_ms}ms · trace：{trace_path}（{trace_path.exists() and '已落盘 ✓'}）")
    if run.truncated:
        print("⚠ 回答遭遇截断")


if __name__ == "__main__":
    main()
