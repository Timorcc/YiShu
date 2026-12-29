"""chat 路由：多轮对话（ReAct + 阶段4 记忆）。"""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.deps import AppDeps
from app.deps import Deps

router = APIRouter()


class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, description="会话 id（不给则新开）")
    message: str = Field(min_length=1, max_length=2000)


class ChatStep(BaseModel):
    step: int
    actions: list[str]  # 如 ["cast_liuyao({...})", "search_corpus({...})"]
    finish_reason: str


class ChatResponse(BaseModel):
    session_id: str
    answer: str
    steps: list[ChatStep]
    total_ms: int


@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, deps: AppDeps = Deps) -> ChatResponse:
    sid = req.session_id or deps.session_manager.new_session(title=req.message[:40])
    run = deps.react_agent.run(req.message, session_id=sid)
    steps = [
        ChatStep(
            step=s.step,
            actions=[f"{tc.name}({tc.arguments})" for tc in s.llm_response.tool_calls] or [],
            finish_reason=s.llm_response.finish_reason,
        )
        for s in run.steps
    ]
    return ChatResponse(session_id=sid, answer=run.answer, steps=steps, total_ms=run.total_ms)
