"""依赖装配：lifespan 启动时构造一次的全局单例（阶段6）。

"薄路由"的支撑设施：路由通过 Depends 拿到门面，永远不自己构造。
Deps 依赖标记也在这里（routers 从本模块导入——避免 routers→main 的
循环导入；main 只做装配与挂载）。
"""

from dataclasses import dataclass

from fastapi import Depends, Request

from core.config import Settings, get_settings


@dataclass
class AppDeps:
    """HTTP 层可见的全部门面（均为阶段 1~5 既有产物）。"""

    settings: Settings
    react_agent: object  # core.agent.react.ReActAgent（chat 路由）
    skill_runner: object  # core.agent.orchestrator.SkillRunner（divination 路由）
    liuyao_skill: object  # core.agent.skills.SkillSpec
    session_manager: object  # core.agent.memory.SessionManager
    archive: object  # core.agent.memory.DivinationArchive
    retriever: object  # core.rag.retriever.Retriever（search 路由）


def _from_state(request: Request) -> AppDeps:
    return request.app.state.deps


Deps = Depends(_from_state)  # 各路由共享的依赖标记（经 app.state 解引用）


def build_deps() -> AppDeps:
    settings = get_settings()

    from core.agent.llm import build_llm
    from core.agent.memory import build_memory
    from core.agent.orchestrator import SkillRunner
    from core.agent.react import ReActAgent
    from core.agent.skills import load_skill
    from core.agent.tools import build_default_registry
    from core.corpus.models import ChunkStrategy
    from core.rag.embeddings import build_embedder
    from core.rag.retriever import Retriever
    from core.rag.vector_store import build_vector_store

    session_mgr, archive, trace_store = build_memory("sqlite:///data/yishu.db")
    skill = load_skill("core/agent/skills/liuyao_duan.yaml")
    react_agent = ReActAgent(
        build_llm(settings),
        build_default_registry(settings),
        session_manager=session_mgr,
        archive=archive,
        trace_store=trace_store,  # P-015：阶段4 设计的 trace 入库——Web 装配曾漏接线
    )
    skill_runner = SkillRunner(
        build_default_registry(settings),
        build_llm(settings),
        archive=archive,
        skill_prompt=skill.prompt,
        trace_path="data/traces/divination-web.jsonl",  # P-015：节点耗时/LLM usage 留痕（JSONL 追加，run_id 区分）
    )
    retriever = Retriever(
        build_embedder(settings),
        build_vector_store(settings, ChunkStrategy.CHAPTER),  # 阶段1 评估结论
    )
    return AppDeps(
        settings=settings,
        react_agent=react_agent,
        skill_runner=skill_runner,
        liuyao_skill=skill,
        session_manager=session_mgr,
        archive=archive,
        retriever=retriever,
    )
