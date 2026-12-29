"""ReAct 循环：思考 → 工具 → 观察 → 收敛（阶段3 · 模块3）。

设计文档：docs/模块设计/13-ReAct循环react.md。

循环本体刻意薄——因为前两个模块把脏活都干了：
- llm.py 的 finish_reason 就是循环控制信号（协议设计决定循环实现）：
  tool_calls=继续 / stop=收尾 / length=截断需处理；
- tools.py 的 execute 收口一切异常（{"error":…} 回传模型），循环永不崩。

本模块加的四个保护（每个对应"没有它会发生什么"）：
1. max_steps 死循环保护（失控=无限账单）；
2. length 截断重试一次（静默半截断卦是幻觉来源）；
3. trace 留痕（架构原则 3：先文件后库）；
4. 坏 JSON 参数自愈：arguments 空的调用把"参数 JSON 不合法"作为
   error 结果回传（raw_arguments 保留在 llm.py 里），模型自己修。
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from core.agent.llm import ChatMessage, LLMClient, LLMResponse, ToolCall
from core.agent.tools import ToolRegistry
from core.obs.trace import TraceRecorder

DEFAULT_SYSTEM_PROMPT = """你是一位六爻断卦助手（基于《增删卜易》，仅传统文化学习参考，不构成预测或决策建议）。

工作纪律：
1. 断卦流程：先明确卦象来源——用户给出六掷（单/拆/重/交）则用 cast_liuyao 排盘；用户要求在线摇卦则先调 get_current_time 取时间再 cast_liuyao(auto)。
2. 断卦结论必须引用 search_corpus 返回的原文：标注出处（如《增删卜易》·卷之三·求财章第六十八）并摘录关键句；无典籍原文支撑的内容必须显式标注"无典籍原文支撑，属于推理参考"。
3. 检索建议：卦名、干支、人名等字面精确查询用 mode="bm25"；口语化问题用默认 hybrid。
4. 排盘信息（世应/六亲/旬空/月建）只能来自 cast_liuyao 的返回，不得自行推算。
5. 回答末尾保留免责声明。"""

MAX_STEPS_DEFAULT = 8


@dataclass
class AgentStep:
    """trace 的最小单元：一个循环步。"""

    step: int
    llm_response: LLMResponse
    tool_calls_executed: list[dict] = field(default_factory=list)  # [{name, arguments, result, elapsed_ms}]
    elapsed_ms: int = 0
    retried_length: bool = False


@dataclass
class AgentRun:
    """一次完整 Agent 运行。steps 即 trace 数据（架构原则 3 的数据源）。"""

    answer: str = ""
    steps: list[AgentStep] = field(default_factory=list)
    total_ms: int = 0
    truncated: bool = False  # length 重试后仍截断


class ReActAgent:
    """循环本体。llm/registry 注入（FakeLLM/FakeRegistry 测试法）。

    阶段4 增 session 支持（memory 注入，向后兼容）：
    - session_manager + archive 注入时，run(session_id=…) 自动加载
      会话历史（短期记忆）并在结束后落档案（长期记忆）+ trace 入库；
    - 不注入（阶段3 用法）则完全无状态，行为不变。
    记忆不注册为工具：模型不该有"管理记忆"的权力——记忆是基础设施。
    """

    def __init__(
        self,
        llm: LLMClient,
        registry: ToolRegistry,
        *,
        max_steps: int = MAX_STEPS_DEFAULT,
        max_tokens: int = 4096,
        temperature: float = 0.3,
        session_manager=None,
        archive=None,
        trace_store=None,
    ) -> None:
        self._llm = llm
        self._registry = registry
        self._max_steps = max_steps
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._session_manager = session_manager
        self._archive = archive
        self._trace_store = trace_store

    def run(
        self,
        user_message: str,
        *,
        system_prompt: str | None = None,
        trace_path: Path | str | None = None,
        session_id: str | None = None,
    ) -> AgentRun:
        recorder = TraceRecorder(trace_path)
        started = TraceRecorder.now_ms()
        messages: list[ChatMessage] = []
        prompt = system_prompt if system_prompt is not None else DEFAULT_SYSTEM_PROMPT
        if prompt:  # None=默认；""=显式关闭（不带 system 消息）
            messages.append(ChatMessage(role="system", content=prompt))
        # 短期记忆：会话历史插在 system 之后、本轮 user 之前
        if session_id is not None and self._session_manager is not None:
            messages.extend(self._session_manager.load_context(session_id))
        messages.append(ChatMessage(role="user", content=user_message))

        run = AgentRun()
        specs = self._registry.specs()

        for step_no in range(1, self._max_steps + 1):
            step_started = TraceRecorder.now_ms()
            resp = self._llm.chat(messages, specs, temperature=self._temperature)
            step = AgentStep(step=step_no, llm_response=resp)

            if resp.finish_reason == "length":
                # 截断保护：丢弃重试一次（不改 messages，同参数再问）；
                # 仍截断则把已有内容带 [截断] 标记作为回答
                resp = self._llm.chat(messages, specs, temperature=self._temperature)
                step.retried_length = True
                step.llm_response = resp
                if resp.finish_reason == "length":
                    run.answer = (resp.content or "") + "\n[回答被截断]"
                    run.truncated = True
                    step.elapsed_ms = TraceRecorder.now_ms() - step_started
                    run.steps.append(step)
                    _record_step(recorder, step)
                    break

            if resp.tool_calls:
                messages.append(ChatMessage(role="assistant", content=resp.content, tool_calls=list(resp.tool_calls)))
                for tc in resp.tool_calls:
                    execution = self._execute_tool_call(tc)
                    step.tool_calls_executed.append(execution)
                    # 回传观察（工具结果；坏 JSON 参数的 error 也走这条路径——协议内自愈）
                    messages.append(ChatMessage(role="tool", tool_call_id=tc.id, content=execution["result"]))
                step.elapsed_ms = TraceRecorder.now_ms() - step_started
                run.steps.append(step)
                _record_step(recorder, step)
                continue

            # stop：收尾
            run.answer = resp.content
            step.elapsed_ms = TraceRecorder.now_ms() - step_started
            run.steps.append(step)
            _record_step(recorder, step)
            break
        else:
            # 死循环保护触发：步数用尽，请模型基于已有信息收尾（最后一轮机会）
            messages.append(
                ChatMessage(role="user", content="[系统提示] 已达到最大工具调用步数，请立即基于以上已有信息作答，不要再调用工具。")
            )
            resp = self._llm.chat(messages, None, temperature=self._temperature)
            run.answer = resp.content or "[步数用尽且模型未给出回答]"
            step = AgentStep(step=self._max_steps + 1, llm_response=resp, elapsed_ms=TraceRecorder.now_ms() - started)
            run.steps.append(step)
            _record_step(recorder, step)

        run.total_ms = TraceRecorder.now_ms() - started
        recorder.record(step=0, record_type="run_summary", payload={"answer_len": len(run.answer), "n_steps": len(run.steps), "total_ms": run.total_ms, "truncated": run.truncated})
        # ---- 阶段4：记忆落库（session 模式才有）--------------------------
        if session_id is not None and self._session_manager is not None:
            self._session_manager.append_turn(session_id, user_message, run.answer)
            if self._archive is not None:
                record = self._extract_divination(session_id, user_message, run)
                if record is not None:
                    self._archive.save(record)
        if self._trace_store is not None:
            self._trace_store.save_run(recorder.run_id, run.steps)
        return run

    def _extract_divination(self, session_id: str, question: str, run: AgentRun):
        """从本次运行的工具执行里抽取卦盘（有排盘才建档——纯闲聊不建档）。"""
        chart_dump = None
        for step in run.steps:
            for execution in step.tool_calls_executed:
                if execution["name"] == "cast_liuyao":
                    try:
                        payload = json.loads(execution["result"])
                        if "ben_gua" in payload and "error" not in payload:
                            chart_dump = payload
                    except json.JSONDecodeError:
                        pass
        if chart_dump is None:
            return None
        # 引用出处：从检索结果里抽 citation（幻觉红线审计字段）
        citations: list[str] = []
        for step in run.steps:
            for execution in step.tool_calls_executed:
                if execution["name"] == "search_corpus":
                    try:
                        payload = json.loads(execution["result"])
                        for item in payload.get("results", []):
                            c = item.get("citation", "")
                            if c and c not in citations:
                                citations.append(c)
                    except json.JSONDecodeError:
                        pass
        from core.agent.memory import DivinationRecord

        return DivinationRecord(
            session_id=session_id,
            question=question,
            chart_dump=chart_dump,
            answer=run.answer,
            citations=citations,
        )

    def _execute_tool_call(self, tc: ToolCall) -> dict:
        """执行单次工具调用（计时 + trace）。"""
        t0 = TraceRecorder.now_ms()
        if not tc.arguments and tc.raw_arguments and tc.raw_arguments.strip() not in ("", "{}"):
            # 保护 4：坏 JSON 参数——作为 error 结果回传，模型自愈
            result = '{"error": "工具参数 JSON 不合法，请重新调用并给出合法 JSON 对象"}'
        else:
            result = self._registry.execute(tc.name, tc.arguments)
        return {
            "name": tc.name,
            "arguments": tc.arguments,
            "result": result,
            "elapsed_ms": TraceRecorder.now_ms() - t0,
        }


def _record_step(recorder: TraceRecorder, step: AgentStep) -> None:
    """单步落痕：LLM 响应摘要 + 全部工具执行明细（含耗时/usage）。"""
    recorder.record(
        step=step.step,
        record_type="llm_response",
        payload={
            "finish_reason": step.llm_response.finish_reason,
            "content": step.llm_response.content[:400],
            "n_tool_calls": len(step.llm_response.tool_calls),
            "usage": step.llm_response.usage,
            "elapsed_ms": step.elapsed_ms,
            "retried_length": step.retried_length,
        },
    )
    for execution in step.tool_calls_executed:
        recorder.record(
            step=step.step,
            record_type="tool_execution",
            payload={
                "name": execution["name"],
                "arguments": execution["arguments"],
                "result": execution["result"][:600],  # 截长存档（全文在对话里）
                "elapsed_ms": execution["elapsed_ms"],
            },
        )


def build_agent(settings, *, max_steps: int = MAX_STEPS_DEFAULT, with_memory: bool = False, db_url: str = "sqlite:///data/yishu.db") -> ReActAgent:
    """工厂：llm + 默认工具注册表一次装配（与 build_embedder 同款模式）。

    with_memory=True 时注入记忆三件套（短期/档案/trace 入库）——
    run(session_id=…) 即多轮有状态；不开启则阶段3 无状态行为。
    """
    from core.agent.llm import build_llm
    from core.agent.tools import build_default_registry

    kwargs: dict = {}
    if with_memory:
        from core.agent.memory import build_memory

        session_mgr, archive, trace_store = build_memory(db_url)
        kwargs = {"session_manager": session_mgr, "archive": archive, "trace_store": trace_store}
    return ReActAgent(build_llm(settings), build_default_registry(settings), max_steps=max_steps, **kwargs)
