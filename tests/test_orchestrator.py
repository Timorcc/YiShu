"""Skill + DAG 执行器测试（全离线：Fake 注册表 + FakeLLM 队列）。"""

import json
from pathlib import Path

import pytest
import yaml

from core.agent.orchestrator import SkillRunner, _substitute
from core.agent.skills import SkillRouter, SkillSpec, NodeSpec, load_builtin_skills, load_skill

SKILL_YAML = Path("core/agent/skills/liuyao_duan.yaml")


# ---------------------------------------------------------------- 加载与拓扑


def test_load_builtin_liuyao_skill():
    skills = load_builtin_skills()
    assert any(s.name == "liuyao_duan" for s in skills)
    skill = next(s for s in skills if s.name == "liuyao_duan")
    assert set(skill.nodes) == {"now", "chart", "evidence", "interpret", "verify", "archive"}
    assert skill.prompt  # 推理链 prompt 已读入
    assert "九步" in skill.prompt or "9 步" in skill.prompt or "思维链" in skill.prompt


def test_topological_layers():
    skill = load_skill(SKILL_YAML)
    layers = skill.topological_order()
    flat = [n for layer in layers for n in layer]
    assert set(flat) == set(skill.nodes)
    # 次序：now/evidence 无依赖可同层；chart 依赖 now；interpret 依赖 chart+evidence；archive 最后
    assert layers[0] == ["evidence", "now"]
    assert layers[1] == ["chart"]
    assert layers[2] == ["interpret"]
    assert layers[3] == ["verify"]
    assert layers[4] == ["archive"]


def test_cycle_detection():
    bad = SkillSpec(name="bad", nodes={"a": NodeSpec(name="a", tool="t", depends=["b"]), "b": NodeSpec(name="b", tool="t", depends=["a"])})
    with pytest.raises(ValueError, match="环"):
        bad.topological_order()


def test_yaml_validation_errors(tmp_path: Path):
    # 缺 name/nodes
    bad1 = tmp_path / "b1.yaml"
    bad1.write_text("description: 只有描述", encoding="utf-8")
    with pytest.raises(ValueError, match="name/nodes"):
        load_skill(bad1)
    # 节点既非 tool 也非 llm
    bad2 = tmp_path / "b2.yaml"
    bad2.write_text(yaml.safe_dump({"name": "x", "nodes": {"n": {"depends": []}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="tool 或 llm"):
        load_skill(bad2)
    # 未知字段
    bad3 = tmp_path / "b3.yaml"
    bad3.write_text(yaml.safe_dump({"name": "x", "nodes": {"n": {"tool": "t", "bogus": 1}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="未支持字段"):
        load_skill(bad3)


def test_required_params_checked_at_run():
    skill = load_skill(SKILL_YAML)
    runner = SkillRunner(_FakeRegistry())
    with pytest.raises(ValueError, match="question"):
        runner.run(skill, {})  # 缺必填 question


# ---------------------------------------------------------------- 变量替换


def test_substitute_vars():
    ctx = {"params": {"question": "求财"}, "now": {"day_ganzhi": "甲戌"}, "auto_mode": "true"}
    assert _substitute("${params.question}", ctx) == "求财"
    assert _substitute("${now.day_ganzhi}", ctx) == "甲戌"
    assert _substitute("auto=${auto_mode}", ctx) == "auto=true"
    assert _substitute({"k": "${params.question}", "n": 5}, ctx) == {"k": "求财", "n": 5}
    with pytest.raises(KeyError):
        _substitute("${nope.x}", ctx)  # 缺变量显式报错


# ---------------------------------------------------------------- 执行器（Fake 注入）


class _FakeRegistry:
    """记录工具调用的假注册表；cast_liuyao 返回固定盘面。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def specs(self):
        return []

    def execute(self, name: str, args: dict) -> str:
        self.calls.append((name, dict(args)))
        if name == "get_current_time":
            return json.dumps({"day_ganzhi": "甲戌", "date": "2026-12-27", "xun_void": ["申", "酉"]})
        if name == "cast_liuyao":
            assert args.get("auto") == "true" or args.get("coins"), "auto/coins 二选一必须传递"
            return json.dumps({"ben_gua": "艮为山", "palace": "艮宫", "day_ganzhi": args.get("day_ganzhi", ""), "book_layout": ["上爻 官鬼寅木′世"]})
        if name == "search_corpus":
            return json.dumps({"results": [{"citation": "《增删卜易》·卷之三·求财章第六十八", "text": "财旺福兴", "is_case": False}]})
        return json.dumps({"ok": True})


class _FakeArchive:
    def __init__(self) -> None:
        self.saved = []

    def save(self, record) -> int:
        self.saved.append(record)
        return len(self.saved)


class _FakeLLM:
    """记录 messages 的假客户端。"""

    def __init__(self, answer: str = "【最终吉凶判定】小吉。") -> None:
        self.answer = answer
        self.messages = None

    def chat(self, messages, tools=None, *, temperature=0.3):
        self.messages = list(messages)
        from core.agent.llm import LLMResponse

        return LLMResponse(content=self.answer, finish_reason="stop", usage={"total_tokens": 100})


def run_liuyao_skill(llm_answer="断卦完成。"):
    skill = load_skill(SKILL_YAML)
    reg = _FakeRegistry()
    llm = _FakeLLM(llm_answer)
    archive = _FakeArchive()
    runner = SkillRunner(reg, llm, archive=archive, session_id="s-test", skill_prompt=skill.prompt)
    result = runner.run(skill, {"question": "近期求财趋势"})
    return result, reg, llm, archive


def test_full_dag_run_data_flow():
    result, reg, llm, archive = run_liuyao_skill()
    assert not result.errors, result.errors
    assert result.answer == "断卦完成。"
    # 工具执行次序合法：get_current_time 先于 cast_liuyao（层 1 并行 → 层 2）；
    # search_corpus 与 get_current_time 同层（先后无序但都先于 cast）
    names = [n for n, _ in reg.calls]
    assert names.index("get_current_time") < names.index("cast_liuyao")
    assert names.index("search_corpus") < names.index("cast_liuyao")
    # 变量注入：检索的 query 来自 params.question；chart 的 day_ganzhi 来自 now
    search_args = next(a for n, a in reg.calls if n == "search_corpus")
    assert search_args["query"] == "近期求财趋势"
    chart_args = next(a for n, a in reg.calls if n == "cast_liuyao")
    # auto 模式：cast_liuyao 自取当前时间（无 day_ganzhi/date 注入——可选参数不塞）
    assert chart_args["auto"] == "true"
    assert "day_ganzhi" not in chart_args and "date" not in chart_args
    # llm 节点上下文：方法论 prompt + 盘面 + 检索产物
    sys_msg, user_msg = llm.messages[0], llm.messages[1]
    assert "思维链分步推演" in sys_msg.content
    assert "艮为山" in user_msg.content and "求财章第六十八" in user_msg.content
    assert "近期求财趋势" in user_msg.content
    # archive 收到完整数据流（盘面+断语+引用）
    assert len(archive.saved) == 1
    rec = archive.saved[0]
    assert rec.ben_gua == "艮为山" and rec.answer == "断卦完成。"
    assert rec.citations == ["《增删卜易》·卷之三·求财章第六十八"]


def test_manual_coins_routes_to_manual_cast():
    skill = load_skill(SKILL_YAML)
    reg = _FakeRegistry()
    runner = SkillRunner(reg, _FakeLLM(), archive=_FakeArchive(), skill_prompt=skill.prompt)
    runner.run(skill, {"question": "问事", "coins": ["单", "拆", "单", "拆", "单", "拆"], "date": "2026-12-27"})
    chart_args = next(a for n, a in reg.calls if n == "cast_liuyao")
    assert chart_args["auto"] == "false" and chart_args["coins"] == ["单", "拆", "单", "拆", "单", "拆"]
    assert chart_args["date"] == "2026-12-27"  # 前端手动模式的公历起卦日透传


def test_node_error_contained_but_flow_continues():
    """工具 error 不崩 DAG：error 进节点结果，答案照常产出（error 收口纪律）。"""
    skill = load_skill(SKILL_YAML)

    class BoomRegistry(_FakeRegistry):
        def execute(self, name, args):
            if name == "search_corpus":
                return json.dumps({"error": "检索暂不可用"})
            return super().execute(name, args)

    reg = BoomRegistry()
    runner = SkillRunner(reg, _FakeLLM(), archive=_FakeArchive(), skill_prompt=skill.prompt)
    result = runner.run(skill, {"question": "问事"})
    assert result.answer == "【最终吉凶判定】小吉。"
    assert result.errors  # 检索 error 被记录
    # archive 仍然归档（盘面在）
    assert "archived_id" in result.nodes["archive"]


def test_trace_records_each_layer(tmp_path: Path):
    skill = load_skill(SKILL_YAML)
    trace = tmp_path / "t.jsonl"
    runner = SkillRunner(_FakeRegistry(), _FakeLLM(), archive=_FakeArchive(), trace_path=trace, skill_prompt=skill.prompt)
    runner.run(skill, {"question": "问事"})
    lines = [json.loads(x) for x in trace.read_text(encoding="utf-8").splitlines()]
    node_events = [x for x in lines if x["type"] == "node_execution"]
    assert len(node_events) == 6  # 每节点一条（含 verify）
    assert {x["payload"]["node"] for x in node_events} == set(skill.nodes)
    assert any(x["type"] == "skill_summary" for x in lines)


# ---------------------------------------------------------------- 路由


def test_router_match_and_fallback():
    skills = load_builtin_skills()
    router = SkillRouter(skills)
    assert router.match("帮我摇卦问财运") is not None
    assert router.match("占问近期事业") is not None
    assert router.match("今天天气如何") is None  # 未命中 → ReAct 回落
    assert router.get("liuyao_duan").name == "liuyao_duan"
    with pytest.raises(ValueError):
        router.get("不存在的技能")
