"""迷你 trace 记录器：每步 Agent 行为落 JSONL 文件（阶段3 · 架构原则3）。

架构红线："Agent 的工具调用、召回结果、思考步骤、耗时必须留痕"。
本模块先做**文件落痕**（JSONL 追加写）——数据形态稳定后，阶段 4 再平移
SQLite（与"SQLite→pgvector 平移"同款渐进策略：先有数据源，再谈存储）。

每行一个 JSON：{ts, run_id, step, type, payload}——type 分
llm_response / tool_execution / run_summary 三种，同一 run_id 串联。
"""

import json
import time
import uuid
from pathlib import Path


class TraceRecorder:
    """JSONL 追加式留痕。trace_path 为 None 则纯内存不落盘（测试用）。"""

    def __init__(self, trace_path: Path | str | None = None) -> None:
        self._path = Path(trace_path) if trace_path else None
        self._run_id = uuid.uuid4().hex[:12]
        if self._path:
            self._path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def run_id(self) -> str:
        return self._run_id

    def record(self, step: int, record_type: str, payload: dict) -> None:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "run_id": self._run_id,
            "step": step,
            "type": record_type,
            "payload": payload,
        }
        line = json.dumps(entry, ensure_ascii=False)
        if self._path:
            with self._path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")

    @staticmethod
    def now_ms() -> int:
        return int(time.monotonic() * 1000)
