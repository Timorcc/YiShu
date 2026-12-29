"""Skill vs ReAct 对比 smoke（阶段5 验收）：同一断卦问题跑两条路径。

- Skill 路径：liuyao_duan DAG（取时间→摇卦∥检索→九步推理链→归档）——
  确定性编排 + 你的方法论 prompt；
- ReAct 路径：阶段 3 自由循环（模型即兴）——对照基线。

对比口径：步骤完整性（9 步推理链逐条可见）、格式合规（两大块+五小节）、
引用出处、耗时。

用法：
    uv run python scripts/smoke_skill.py ["问题"]
"""
import sys
import time
from datetime import datetime
from pathlib import Path

from core.agent.llm import build_llm
from core.agent.memory import build_memory
from core.agent.orchestrator import SkillRunner
from core.agent.react import build_agent
from core.agent.skills import load_skill, load_builtin_skills, SkillRouter
from core.agent.tools import build_default_registry
from core.config import get_settings

NINE_STEPS = ["用神", "旺衰", "动爻", "格局", "应期", "断语"]
REQUIRED_SECTIONS = ["整体卦势", "过程隐患", "最终吉凶判定", "行事建议"]


def run_skill_path(settings, question: str) -> dict:
    skill = load_skill("core/agent/skills/liuyao_duan.yaml")
    _, archive, _ = build_memory("sqlite:///data/yishu.db")
    runner = SkillRunner(
        build_default_registry(settings),
        build_llm(settings),
        archive=archive,
        trace_path=Path("data/traces") / f"skill-{datetime.now().strftime('%Y%m%d-%H%M%S')}.jsonl",
        skill_prompt=skill.prompt,
    )
    t0 = time.monotonic()
    result = runner.run(skill, {"question": question})
    return {"answer": result.answer, "elapsed": time.monotonic() - t0, "steps": result.n_steps, "errors": result.errors}


def run_react_path(settings, question: str) -> dict:
    agent = build_agent(settings, with_memory=True)
    t0 = time.monotonic()
    run = agent.run(question)
    return {"answer": run.answer, "elapsed": time.monotonic() - t0, "steps": len(run.steps), "errors": []}


def score(answer: str) -> dict:
    return {
        "推理链要素": sum(1 for k in NINE_STEPS if k in answer),
        "格式五小节": sum(1 for k in REQUIRED_SECTIONS if k in answer),
        "引用出处": "《增删卜易》" in answer,
        "推理参考标注": "推理参考" in answer,
        "免责声明": "学习参考" in answer or "不构成" in answer,
    }


def main() -> None:
    question = " ".join(sys.argv[1:]) or "请在线摇一卦，占问近期求财趋势，严格按分步推演断卦并引用原文。"
    settings = get_settings()
    if not settings.zhipu_api_key:
        raise SystemExit("✗ 未配置 ZHIPU_API_KEY")

    router = SkillRouter(load_builtin_skills())
    matched = router.match(question)
    print(f"· 问题：{question}")
    print(f"· SkillRouter：{'命中 liuyao_duan ✓' if matched else '未命中'}\n")

    print("== 路径 A：Skill DAG（确定性编排 + 九步链 prompt）==")
    a = run_skill_path(settings, question)
    print(f"  耗时 {a['elapsed']:.1f}s · {a['steps']} 层节点" + (f" · 错误: {a['errors']}" if a["errors"] else ""))
    sa = score(a["answer"])
    print(f"  质量分：{sa}")
    print(f"  回答前 200 字：{a['answer'][:200]}…\n")

    print("== 路径 B：ReAct（阶段3 自由循环对照）==")
    b = run_react_path(settings, question)
    print(f"  耗时 {b['elapsed']:.1f}s · {b['steps']} 步")
    sb = score(b["answer"])
    print(f"  质量分：{sb}")
    print(f"  回答前 200 字：{b['answer'][:200]}…\n")

    print("== 对比结论 ==")
    print(f"  耗时：Skill {a['elapsed']:.0f}s vs ReAct {b['elapsed']:.0f}s（DAG 层内并行 + 单次大推理 vs 多轮循环）")
    print(f"  推理链要素：Skill {sa['推理链要素']}/{len(NINE_STEPS)} vs ReAct {sb['推理链要素']}/{len(NINE_STEPS)}")
    print(f"  格式五小节：Skill {sa['格式五小节']}/4 vs ReAct {sb['格式五小节']}/4")
    print("  · Skill 输出已归档（divinations 表），trace 在 data/traces/")


if __name__ == "__main__":
    main()
