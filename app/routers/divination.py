"""divination 路由：Skill 断卦（SSE 进度流——阶段5 分层 DAG 天然映射进度）。

长任务（单次九步推理可达 3 分钟）不能让 HTTP 挂等——SSE 推进度。
实现：DAG 在工作线程跑，**层完成钩子**向队列 put 事件；SSE generator
从队列读并转发。SkillRunner 增加了 layer_hook 参数（编排器本体不改，
只是加了个观察点——分层结构自带可观测性）。
"""

import json
import queue
import threading

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.deps import AppDeps
from app.deps import Deps

router = APIRouter()

STAGE_LABELS = {
    "now": "取时间",
    "chart": "摇卦排盘",
    "evidence": "检索典籍",
    "interpret": "九步推演（约 2-3 分钟）",
    "archive": "归档",
}


class DivinationRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    coins: list[str] | None = Field(default=None, description="手动六掷（单/拆/重/交×6）；不给则在线摇")
    date: str | None = Field(default=None, description="手动模式的起卦公历日期 YYYY-MM-DD")
    session_id: str | None = None


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/divination")
def divination(req: DivinationRequest, deps: AppDeps = Deps) -> StreamingResponse:
    q: queue.Queue = queue.Queue()

    def layer_hook(layer_no: int, names: list[str], outputs: dict) -> None:
        """每层完成 → 进度事件（chart 层附盘面；各层耗时一并透传——P-015）。"""
        for name in names:
            event: dict = {"stage": name, "msg": STAGE_LABELS.get(name, name)}
            out = outputs.get(name)
            if isinstance(out, dict) and "__elapsed_ms" in out:
                event["ms"] = out["__elapsed_ms"]
            if name == "chart" and isinstance(out, dict):
                event["chart"] = out
            q.put(event)

    def worker() -> None:
        try:
            params: dict = {"question": req.question}
            if req.coins:
                params["coins"] = req.coins
            if req.date:
                params["date"] = req.date
            result = deps.skill_runner.run(deps.liuyao_skill, params, layer_hook=layer_hook)
            citations = []
            for item in result.nodes.get("evidence", {}).get("results") or []:
                c = item.get("citation", "")
                if c and c not in citations:
                    citations.append(c)
            q.put(
                {
                    "stage": "done",
                    "answer": result.answer,
                    "citations": citations,
                    "guard": result.nodes.get("verify", {}).get("guard"),  # 阶段7 引用核验报告
                    "errors": result.errors,
                    "total_ms": result.total_ms,
                    "divination_id": result.nodes.get("archive", {}).get("archived_id"),
                }
            )
        except Exception as exc:  # noqa: BLE001 —— SSE 通道内收口，不能让挂起的流崩
            q.put({"stage": "error", "msg": f"{type(exc).__name__}: {exc}"})

    threading.Thread(target=worker, daemon=True).start()

    def event_stream():
        while True:
            event = q.get()
            yield _sse(event)
            if event.get("stage") in ("done", "error"):
                break

    return StreamingResponse(event_stream(), media_type="text/event-stream")
