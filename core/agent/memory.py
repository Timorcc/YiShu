"""记忆模块：短期（会话上下文）+ 长期（占卦档案）+ trace 入库（阶段4）。

设计文档：docs/模块设计/14-记忆memory.md。

两层记忆分治（本设计的核心认知）：
- **短期 = 对话上下文**（工作记忆，随会话生死）——靠**管理策略**：
  滑动窗口 + 摘要压缩 + **盘面锚定**（结构化事实不进摘要，完整钉住）；
- **长期 = 结构化档案**（经历，跨会话持久）——靠**存储查询**：
  divinations 表（问/摇/断/引用），复盘"准不准"的地基。

不注册为 Agent 工具（模型不该有"管理记忆"的权力）——记忆是基础设施。
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from core.db.models import DivinationRow, SessionRow, TraceEventRow, build_session_factory

# 短期记忆参数：超窗消息由 LLM 摘要压缩；盘面/卦例 JSON 锚定不压缩
WINDOW_SIZE = 12  # 保留最近 N 条消息原样


@dataclass
class DivinationRecord:
    """一次占卦的长期档案（AgentRun 结束时抽取）。"""

    session_id: str
    question: str
    chart_dump: dict  # HexagramChart.model_dump()——本次断的什么盘
    answer: str
    citations: list[str] = field(default_factory=list)  # 引用出处（幻觉红线审计用）
    guard_report: dict | None = None  # 阶段7 引用核验报告（verdict/n_verified/checks）

    @property
    def ben_gua(self) -> str:
        return self.chart_dump.get("ben_gua", "")

    @property
    def bian_gua(self):
        return self.chart_dump.get("bian_gua")

    @property
    def palace(self) -> str:
        return self.chart_dump.get("palace", "")


class SessionManager:
    """短期记忆：会话消息的加载/追加/窗口管理（盘面锚定）。

    messages_json 结构：[{role, content, tool_calls?, tool_call_id?, ts}]。
    盘面锚定：agent_answer 里若含完整卦盘 JSON（阶段3 断卦链路必有），
    加载上下文时**保真注入**——摘要不碰它（结构化事实摘要会失真）。
    """

    def __init__(self, session_factory) -> None:
        self._sf = session_factory

    def new_session(self, title: str = "") -> str:
        sid = uuid.uuid4().hex[:12]
        with self._sf() as db:
            db.add(SessionRow(id=sid, title=title[:200], messages_json=[], created_at=datetime.now()))
            db.commit()
        return sid

    def append_turn(self, session_id: str, user_message: str, agent_answer: str) -> None:
        """追加一轮（user + assistant）。历史原样存储，窗口管理在加载时做。"""
        with self._sf() as db:
            row = db.get(SessionRow, session_id)
            if row is None:
                raise ValueError(f"会话不存在: {session_id}")
            msgs = list(row.messages_json or [])
            msgs.append({"role": "user", "content": user_message, "ts": datetime.now().isoformat()})
            msgs.append({"role": "assistant", "content": agent_answer, "ts": datetime.now().isoformat()})
            row.messages_json = msgs
            db.commit()

    def load_context(self, session_id: str, summarizer=None) -> list:
        """加载会话上下文 → ChatMessage 列表（窗口 + 盘面锚定）。

        summarizer：callable(旧消息列表) -> str，LLM 摘要器（可选；
        None 则旧消息直接截断丢弃——最小行为，测试不依赖网络）。
        盘面锚定：全部历史 assistant 消息中的卦盘 JSON 始终注入
        （从 answer 里捞 "book_layout" 或完整 chart 标记）。
        """
        with self._sf() as db:
            row = db.get(SessionRow, session_id)
            if row is None:
                raise ValueError(f"会话不存在: {session_id}")
            msgs = list(row.messages_json or [])

        from core.agent.llm import ChatMessage

        recent = msgs[-WINDOW_SIZE:]
        dropped = msgs[:-WINDOW_SIZE] if len(msgs) > WINDOW_SIZE else []
        out: list[ChatMessage] = []
        if dropped and summarizer is not None:
            summary = summarizer(dropped)
            out.append(ChatMessage(role="system", content=f"[会话历史摘要]{summary}"))
        # 盘面锚定：任何历史轮的盘面都以保真形态出现（不进摘要）
        for m in dropped:
            if m["role"] == "assistant" and '"book_layout"' in m["content"]:
                # 提取盘面 JSON 段（阶段3 断卦链路的工具结果含完整 chart）
                anchor = _extract_chart_anchor(m["content"])
                if anchor:
                    out.append(ChatMessage(role="system", content=f"[本会话此前卦盘（保真）]\n{anchor}"))
        for m in recent:
            out.append(ChatMessage(role=m["role"], content=m["content"]))
        return out


def _extract_chart_anchor(content: str) -> str | None:
    """从 agent 回答/工具结果文本中提取卦盘 JSON 片段（锚定用）。

    阶段 3 的 cast_liuyao 工具结果是完整盘面 JSON（含 book_layout）——
    按第一个 { 到匹配的 book_layout 数组结束截取；提不到返回 None。
    """
    try:
        start = content.index("{")
        # 找 book_layout 数组：粗暴但可靠——从 start 起截到 ']'
        bl = content.index('"book_layout"')
        end = content.index("]", bl)
        return content[start : end + 1]
    except ValueError:
        return None


class DivinationArchive:
    """长期记忆：占卦档案的存取（卦例历史复盘的数据地基）。"""

    def __init__(self, session_factory) -> None:
        self._sf = session_factory

    def save(self, record: DivinationRecord) -> int:
        with self._sf() as db:
            row = DivinationRow(
                session_id=record.session_id,
                question=record.question,
                ben_gua=record.ben_gua,
                bian_gua=record.bian_gua,
                palace=record.palace,
                day_ganzhi=record.chart_dump.get("day_ganzhi"),
                month=record.chart_dump.get("month"),
                chart_json=record.chart_dump,
                answer=record.answer,
                citations_json=record.citations,
                citations_verified=record.guard_report,
                created_at=datetime.now(),
            )
            db.add(row)
            db.commit()
            return row.id

    def recent(self, limit: int = 10) -> list[DivinationRow]:
        with self._sf() as db:
            return list(db.query(DivinationRow).order_by(DivinationRow.id.desc()).limit(limit))

    def by_gua(self, ben_gua: str, limit: int = 20) -> list[DivinationRow]:
        with self._sf() as db:
            return list(db.query(DivinationRow).filter(DivinationRow.ben_gua == ben_gua).order_by(DivinationRow.id.desc()).limit(limit))

    def get(self, record_id: int) -> DivinationRow | None:
        """按主键取单条档案（阶段6 API 用）。"""
        with self._sf() as db:
            return db.get(DivinationRow, record_id)


class TraceStore:
    """trace 入库：阶段3 JSONL 的结构化平移（字段一一对应，语义不变）。"""

    def __init__(self, session_factory) -> None:
        self._sf = session_factory

    def save_run(self, run_id: str, steps: list) -> None:
        """AgentRun（react.AgentStep 列表）→ trace_events 行。"""
        with self._sf() as db:
            ts = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
            for step in steps:
                db.add(
                    TraceEventRow(
                        run_id=run_id,
                        step=step.step,
                        type="llm_response",
                        payload_json={
                            "finish_reason": step.llm_response.finish_reason,
                            "content": step.llm_response.content[:400],
                            "n_tool_calls": len(step.llm_response.tool_calls),
                            "usage": step.llm_response.usage,
                            "elapsed_ms": step.elapsed_ms,
                            "retried_length": step.retried_length,
                        },
                        ts=ts,
                    )
                )
                for execution in step.tool_calls_executed:
                    db.add(
                        TraceEventRow(
                            run_id=run_id,
                            step=step.step,
                            type="tool_execution",
                            payload_json={
                                "name": execution["name"],
                                "arguments": execution["arguments"],
                                "result": execution["result"][:600],
                                "elapsed_ms": execution["elapsed_ms"],
                            },
                            ts=ts,
                        )
                    )
            db.commit()

    def stats(self) -> dict:
        """可观测性统计：按 run 聚合 tokens/工具次数。"""
        with self._sf() as db:
            events = list(db.query(TraceEventRow).order_by(TraceEventRow.id))
        runs: dict[str, dict] = {}
        for ev in events:
            slot = runs.setdefault(ev.run_id, {"n_llm": 0, "n_tools": 0, "total_tokens": 0, "steps": set()})
            if ev.type == "llm_response":
                slot["n_llm"] += 1
                slot["total_tokens"] += int(ev.payload_json.get("usage", {}).get("total_tokens") or 0)
                slot["steps"].add(ev.step)
            elif ev.type == "tool_execution":
                slot["n_tools"] += 1
        return {
            "n_runs": len(runs),
            "n_events": len(events),
            "total_tokens": sum(s["total_tokens"] for s in runs.values()),
            "total_tool_calls": sum(s["n_tools"] for s in runs.values()),
            "runs": {rid: {k: (sorted(v) if k == "steps" else v) for k, v in s.items()} for rid, s in runs.items()},
        }


def build_memory(db_url: str = "sqlite:///data/yishu.db") -> tuple:
    """工厂：引擎 + 三个管理器。测试用 sqlite:///:memory:。"""
    from core.db.models import build_engine

    engine = build_engine(db_url)
    sf = build_session_factory(engine)
    return SessionManager(sf), DivinationArchive(sf), TraceStore(sf)
