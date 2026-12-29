"""history 路由：占卦档案（阶段4 长期记忆的查询化）。"""

from fastapi import APIRouter, HTTPException

from app.deps import AppDeps
from app.deps import Deps

router = APIRouter()


def _row_summary(row) -> dict:
    return {
        "id": row.id,
        "session_id": row.session_id,
        "question": row.question,
        "ben_gua": row.ben_gua,
        "bian_gua": row.bian_gua,
        "palace": row.palace,
        "day_ganzhi": row.day_ganzhi,
        "created_at": row.created_at.isoformat(),
        "answer_preview": row.answer[:120],
        "citations": row.citations_json,
        "citations_verified": getattr(row, "citations_verified", None),  # 阶段7 核验报告
    }


@router.get("/history")
def list_history(limit: int = 20, deps: AppDeps = Deps) -> list[dict]:
    limit = max(1, min(limit, 100))
    return [_row_summary(r) for r in deps.archive.recent(limit)]


@router.get("/history/{record_id}")
def get_history(record_id: int, deps: AppDeps = Deps) -> dict:
    row = deps.archive.get(record_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"档案 {record_id} 不存在")
    out = _row_summary(row)
    out["answer"] = row.answer
    out["chart"] = row.chart_json
    return out
