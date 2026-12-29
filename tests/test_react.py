"""ReAct 循环测试：Fake 队列测试法（脚本化 LLM 响应，多轮循环成为
确定性测试对象）——外部依赖注入思想第三处复用（embedding/llm/react）。
"""

import json
from pathlib import Path

from core.agent.llm import ChatMessage, LLMResponse, ToolCall, ToolSpec
from core.agent.react import ReActAgent
from core.agent.tools import ToolRegistry


def tool_call_resp(*calls: tuple[str, str, dict]):
    """构造 tool_calls 响应：calls = (id, name, arguments)。"""
    return LLMResponse(
        content="",
        tool_calls=[ToolCall(id=i, name=n, arguments=a, raw_arguments=json.dumps(a)) for i, n, a in calls],
        finish_reason="tool_calls",
    )


def stop_resp(text: str) -> LLMResponse:
    return LLMResponse(content=text, finish_reason="stop", usage={"total_tokens": 9})


class FakeLLM:
    """按调用序吐预设响应的假客户端（队列耗尽即 AssertionError）。"""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[list[ChatMessage]] = []

    def chat(self, messages, tools=None, *, temperature=0.3) -> LLMResponse:
        self.calls.append(list(messages))
        return self.responses.pop(0)


class FakeRegistry(ToolRegistry):
    """记录执行的注册表。"""

    def __init__(self) -> None:
        super().__init__()
        self.executed: list[tuple[str, dict]] = []

    def execute(self, name: str, arguments: dict) -> str:
        self.executed.append((name, arguments))
        return json.dumps({"ok": True, "echo": arguments}, ensure_ascii=False)


def make_registry() -> FakeRegistry:
    reg = FakeRegistry()
    reg.register(ToolSpec(name="probe", description="x", parameters={}), lambda a: {"unused": 1})
    return reg


# ---------------------------------------------------------------- 基本循环


def test_direct_answer_single_step():
    agent = ReActAgent(FakeLLM([stop_resp("直接回答")]), make_registry())
    run = agent.run("你好")
    assert run.answer == "直接回答"
    assert len(run.steps) == 1 and run.steps[0].llm_response.finish_reason == "stop"
    assert not run.truncated


def test_single_tool_then_answer():
    llm = FakeLLM([tool_call_resp(("c1", "probe", {"x": 1})), stop_resp("用完工具了")])
    reg = make_registry()
    run = ReActAgent(llm, reg).run("查一下")
    assert run.answer == "用完工具了"
    assert reg.executed == [("probe", {"x": 1})]
    assert len(run.steps) == 2
    # 第二轮的 messages 应含 assistant(tool_calls) 与 tool 结果
    round2 = llm.calls[1]
    roles = [m.role for m in round2]
    assert roles[-2:] == ["assistant", "tool"]
    assert round2[-1].tool_call_id == "c1"


def test_multi_tool_chain():
    """模拟真实链：取时间 → 排盘 → 检索 → 答（三个工具两轮调用）。"""
    llm = FakeLLM(
        [
            tool_call_resp(("c1", "get_current_time", {})),
            tool_call_resp(("c2", "cast_liuyao", {"auto": True}), ("c3", "search_corpus", {"query": "求财"})),
            stop_resp("卦已排出，检索完成，引用原文……"),
        ]
    )
    reg = make_registry()
    run = ReActAgent(llm, reg).run("在线摇卦问财运")
    assert run.answer.startswith("卦已排出")
    assert [name for name, _ in reg.executed] == ["get_current_time", "cast_liuyao", "search_corpus"]
    assert len(run.steps) == 3


def test_system_prompt_included():
    llm = FakeLLM([stop_resp("好")])
    ReActAgent(llm, make_registry()).run("问")
    assert llm.calls[0][0].role == "system"
    assert "断卦" in llm.calls[0][0].content  # 默认 prompt 含断卦纪律
    # system_prompt="" 显式关闭（None = 用默认，语义同文档）
    llm2 = FakeLLM([stop_resp("好")])
    ReActAgent(llm2, make_registry()).run("问", system_prompt="")
    assert llm2.calls[0][0].role == "user"


# ---------------------------------------------------------------- 四个保护


def test_max_steps_dead_loop_guard():
    """死循环保护：永远 tool_calls → max_steps 截停，最后强制收尾。"""
    loop = tool_call_resp(("cx", "probe", {"i": 0}))
    llm = FakeLLM([loop] * 4 + [stop_resp("被迫收尾")])  # max_steps=4
    reg = make_registry()
    run = ReActAgent(llm, reg, max_steps=4).run("循环")
    assert run.answer == "被迫收尾"
    assert len(reg.executed) == 4  # 工具恰好执行 4 次
    assert len(run.steps) == 5  # 4 轮循环 + 1 步强制收尾


def test_length_retry_once():
    """length 截断：丢弃重试一次成功 → 正常 answer，truncated=False。"""
    llm = FakeLLM(
        [
            LLMResponse(content="半截", finish_reason="length"),
            stop_resp("完整回答"),
        ]
    )
    run = ReActAgent(llm, make_registry()).run("问")
    assert run.answer == "完整回答"
    assert not run.truncated
    assert run.steps[0].retried_length is True
    assert len(llm.calls) == 2  # 重试恰好一次


def test_length_retry_still_truncated():
    llm = FakeLLM(
        [
            LLMResponse(content="半截", finish_reason="length"),
            LLMResponse(content="还是半截", finish_reason="length"),
        ]
    )
    run = ReActAgent(llm, make_registry()).run("问")
    assert run.truncated is True
    assert "[回答被截断]" in run.answer


def test_bad_json_arguments_self_heal():
    """坏 JSON 参数：arguments 空 + raw 非空 → error 回传模型，循环不崩。"""
    bad = ToolCall(id="b1", name="probe", arguments={}, raw_arguments="{oops")
    llm = FakeLLM(
        [
            LLMResponse(content="", tool_calls=[bad], finish_reason="tool_calls"),
            stop_resp("看到参数错误，我重试"),
        ]
    )
    reg = make_registry()
    run = ReActAgent(llm, reg).run("问")
    assert run.answer == "看到参数错误，我重试"
    # 坏 JSON 不进注册表（防炸），错误已回传
    assert reg.executed == []
    # 观察消息内容是错误提示
    tool_msg = llm.calls[1][-1]
    assert "JSON 不合法" in tool_msg.content


# ---------------------------------------------------------------- trace 落痕


def test_trace_jsonl_written(tmp_path: Path):
    trace_file = tmp_path / "traces" / "t.jsonl"
    llm = FakeLLM([tool_call_resp(("c1", "probe", {"a": 1})), stop_resp("完成")])
    ReActAgent(llm, make_registry()).run("问", trace_path=trace_file)
    assert trace_file.exists()
    lines = [json.loads(x) for x in trace_file.read_text(encoding="utf-8").splitlines()]
    types = [x["type"] for x in lines]
    assert "llm_response" in types and "tool_execution" in types and "run_summary" in types
    run_ids = {x["run_id"] for x in lines}
    assert len(run_ids) == 1  # 同一 run 串联
    tool_line = next(x for x in lines if x["type"] == "tool_execution")
    assert tool_line["payload"]["name"] == "probe"
    assert "elapsed_ms" in tool_line["payload"]
    summary = next(x for x in lines if x["type"] == "run_summary")
    assert summary["payload"]["n_steps"] == 2


def test_total_ms_and_usage_in_steps():
    llm = FakeLLM([stop_resp("答")])
    run = ReActAgent(llm, make_registry()).run("问")
    assert run.total_ms >= 0 and run.steps[0].llm_response.usage == {"total_tokens": 9}
