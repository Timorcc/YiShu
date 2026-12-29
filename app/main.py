"""FastAPI 薄路由层（阶段6）：校验 → 调 core 门面 → 组装。

架构纪律：app/ 零业务逻辑——断卦怎么跑、记忆怎么存、检索怎么融合，
全部是阶段 1~5 既有模块的事。路由只认门面（build_agent/SkillRunner/
Retriever/记忆三件套），改业务永远回 core/，不在 HTTP 层长出来。

启动：uv run uvicorn app.main:app --port 8100
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.deps import build_deps
from app.routers import chat, divination, history, search

_STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """单例装配：启动时构造一次（bge 模型/BM25 索引/DB 引擎不重复加载）。

    已有 deps 则跳过（测试预置 Fake 时 lifespan 不覆盖——TestClient 的
    with 会触发本函数，不跳过会把 Fake 换成真门面，打到真实 API）。
    """
    if getattr(app.state, "deps", None) is None:
        app.state.deps = build_deps()
    yield
    app.state.deps = None


app = FastAPI(title="易枢 YiShu", version="0.1.0", lifespan=lifespan)

# 前端 dev 5175 跨域（端口约定见 AGENTS.md）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5175", "http://localhost:5175"],
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(chat.router, prefix="/api", tags=["chat"])
app.include_router(divination.router, prefix="/api", tags=["divination"])
app.include_router(history.router, prefix="/api", tags=["history"])
app.include_router(search.router, prefix="/api", tags=["search"])


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "yishu-api"}


# 生产模式：Vue 构建产物（frontend/dist 拷贝到 app/static）由 8100 托管。
# mount 必须最后：StaticFiles(html=True) 会吞掉一切未注册路径（含 /api/*）——
# 先注册 API 路由再挂静态，顺序错了 API 就 404（本次实测踩过）。
if (_STATIC / "index.html").exists():
    app.mount("/", StaticFiles(directory=_STATIC, html=True), name="static")
