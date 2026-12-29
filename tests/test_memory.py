"""记忆模块测试：SQLite :memory: 全离线。

覆盖：会话窗口/盘面锚定、档案往返、trace 入库统计、Agent 集成
（FakeLLM 两轮对话——第二轮上下文里能看到第一轮）。
"""

import json

from core.agent.memory import DivinationRecord, build_memory
from core.agent.react import ReActAgent
from tests.test_react import FakeLLM, FakeRegistry, stop_resp, tool_call_resp

DB = "sqlite:///:memory:"


def make_memory():
    return build_memory(DB)


# ---------------------------------------------------------------- 短期记忆


def test_session_roundtrip_and_window():
    sm, _, _ = make_memory()
    sid = sm.new_session("测试会话")
    sm.append_turn(sid, "问题一", "回答一")
    sm.append_turn(sid, "问题二", "回答二")
    ctx = sm.load_context(sid)
    roles = [m.role for m in ctx]
    assert ("user", "assistant", "user", "assistant") == tuple(roles[-4:])
    assert ctx[-4].content == "问题一"


def test_window_trims_with_chart_anchor():
    """超窗：旧消息丢弃，但含卦盘 JSON 的旧回答以"盘面锚定"保真注入。"""
    sm, _, _ = make_memory()
    sid = sm.new_session()
    chart_answer = json.dumps({"ben_gua": "艮为山", "book_layout": ["上爻 官鬼寅木′世", "初爻 兄弟辰土″"], "palace": "艮宫"}, ensure_ascii=False)
    for i in range(10):  # 20 条消息 > WINDOW_SIZE=12
        sm.append_turn(sid, f"问{i}", chart_answer if i == 0 else f"答{i}")
    ctx = sm.load_context(sid)
    joined = "".join(m.content for m in ctx)
    assert "艮为山" in joined  # 盘面没丢（锚定生效）
    assert "问9" in joined and "答9" in joined  # 窗口内最近消息原样在


def test_missing_session_raises():
    sm, _, _ = make_memory()
    import pytest

    with pytest.raises(ValueError):
        sm.load_context("no-such-id")


# ---------------------------------------------------------------- 长期档案


def test_archive_save_and_query():
    _, archive, _ = make_memory()
    chart = {"ben_gua": "兑为泽", "bian_gua": "泽天夬", "palace": "兑宫", "day_ganzhi": "甲戌", "month": "子"}
    rid = archive.save(DivinationRecord(session_id="s1", question="问财", chart_dump=chart, answer="小吉", citations=["《增删卜易》·卷之三·求财章第六十八"]))
    assert rid >= 1
    rows = archive.recent(5)
    assert rows[0].ben_gua == "兑为泽" and rows[0].bian_gua == "泽天夬"
    assert rows[0].chart_json["palace"] == "兑宫"  # 完整盘面可还原
    assert rows[0].citations_json == ["《增删卜易》·卷之三·求财章第六十八"]
    # 按卦查询
    chart2 = {"ben_gua": "兑为泽", "palace": "兑宫"}
    archive.save(DivinationRecord(session_id="s2", question="又问", chart_dump=chart2, answer="…"))
    archive.save(DivinationRecord(session_id="s3", question="别的卦", chart_dump={"ben_gua": "艮为山", "palace": "艮宫"}, answer="…"))
    assert len(archive.by_gua("兑为泽")) == 2
    assert len(archive.by_gua("艮为山")) == 1


# ---------------------------------------------------------------- trace 入库


def test_trace_store_save_and_stats():
    _, _, store = make_memory()
    # 构造一个两步 run（一步工具、一步收尾）
    from tests.test_react import FakeLLM, make_registry

    llm = FakeLLM([tool_call_resp(("c1", "probe", {"a": 1})), stop_resp("完成")])
    agent = ReActAgent(llm, make_registry())
    run = agent.run("问")  # 无 session——纯拿 AgentRun
    store.save_run("run_x", run.steps)
    stats = store.stats()
    assert stats["n_runs"] == 1
    assert stats["total_tool_calls"] == 1
    assert stats["total_tokens"] == 9  # stop_resp 的 usage


# ---------------------------------------------------------------- Agent 集成


def test_agent_with_session_two_rounds():
    """验收场景（离线版）：第一轮摇卦、第二轮追问——上下文可见第一轮。"""
    sm, archive, store = make_memory()
    chart_result = json.dumps({"ben_gua": "艮为山", "palace": "艮宫", "book_layout": ["上爻 官鬼寅木′世"], "day_ganzhi": "癸亥"}, ensure_ascii=False)

    class ChartRegistry(FakeRegistry):
        def execute(self, name, arguments):
            self.executed.append((name, arguments))
            if name == "cast_liuyao":
                return chart_result
            return json.dumps({"ok": True}, ensure_ascii=False)

    # 第一轮：调排盘工具 + 收尾
    llm1 = FakeLLM([tool_call_resp(("c1", "cast_liuyao", {"coins": ["拆"] * 6})), stop_resp("这是艮为山卦的断语")])
    agent = ReActAgent(llm1, ChartRegistry(), session_manager=sm, archive=archive, trace_store=store)
    sid = sm.new_session("占卦会话")
    run1 = agent.run("帮我排一卦", session_id=sid)
    assert run1.answer == "这是艮为山卦的断语"

    # 第二轮：FakeLLM 收到的 messages 应含第一轮的 user/assistant（短期记忆）
    llm2 = FakeLLM([stop_resp("艮为山的世爻是官鬼寅木。")])
    agent2 = ReActAgent(llm2, ChartRegistry(), session_manager=sm, archive=archive, trace_store=store)
    run2 = agent2.run("刚才那卦的世爻是什么？", session_id=sid)
    all_ctx = "".join(m.content for m in llm2.calls[0])
    assert "帮我排一卦" in all_ctx and "艮为山" in all_ctx  # 第一轮内容可见
    assert run2.answer == "艮为山的世爻是官鬼寅木。"

    # 档案：第一轮有排盘 → 建档 1 条（第二轮没排盘不建档）
    rows = archive.recent(10)
    assert len(rows) == 1 and rows[0].ben_gua == "艮为山"
    assert rows[0].session_id == sid
    # trace：两轮都入库
    stats = store.stats()
    assert stats["n_runs"] == 2


def test_agent_no_memory_backward_compatible():
    """阶段3 无状态行为零回归：不注入记忆 → session_id 报错前先不崩。"""
    llm = FakeLLM([stop_resp("答")])
    agent = ReActAgent(llm, FakeRegistry())  # 无记忆
    run = agent.run("普通问题")  # 不带 session_id
    assert run.answer == "答"


def test_pure_chat_no_divination_record():
    """没有排盘工具调用的运行不建档（纯闲聊 ≠ 占卦）。"""
    sm, archive, store = make_memory()
    llm = FakeLLM([stop_resp("闲聊回答")])
    agent = ReActAgent(llm, FakeRegistry(), session_manager=sm, archive=archive, trace_store=store)
    sid = sm.new_session()
    agent.run("你好呀", session_id=sid)
    assert archive.recent(10) == []
