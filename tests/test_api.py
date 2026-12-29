"""API 路由测试：TestClient + Fake deps 注入（不加载 bge/不联网/内存库）。

外部依赖注入手法第五处复用：lifespan 的 build_deps 换成 Fake——
路由层（校验/组装/SSE 事件序）成为确定性测试对象。
"""

import json

from fastapi.testclient import TestClient

from core.agent.llm import LLMResponse


class FakeSessionManager:
    def __init__(self) -> None:
        self.sid = "s-fake"

    def new_session(self, title: str = "") -> str:
        return self.sid

    def append_turn(self, *a, **k) -> None:
        pass

    def load_context(self, sid) -> list:
        return []


class FakeAgentRun:
    def __init__(self, answer: str) -> None:
        from core.agent.react import AgentStep

        resp = LLMResponse(content=answer, finish_reason="stop", usage={"total_tokens": 42})
        self.answer = answer
        self.steps = [AgentStep(step=1, llm_response=resp, elapsed_ms=10)]
        self.total_ms = 10


class FakeReactAgent:
    def __init__(self, answer: str = "测试回答") -> None:
        self.answer = answer
        self.calls: list[str] = []

    def run(self, message, session_id=None, **k):
        self.calls.append(message)
        return FakeAgentRun(self.answer)


class FakeSkillRunner:
    def __init__(self) -> None:
        self.params_seen: dict | None = None

    def run(self, skill, params, layer_hook=None):
        self.params_seen = params
        # 模拟分层 DAG 的 layer_hook 序列（同步触发——SSE 测试里顺序消费）
        if layer_hook:
            layer_hook(1, ["now", "evidence"], {"now": {"day_ganzhi": "甲戌"}, "evidence": {"results": []}})
            layer_hook(2, ["chart"], {"chart": {"ben_gua": "艮为山", "palace": "艮宫", "lines": []}})
            layer_hook(3, ["interpret"], {"interpret": {"answer": "【最终吉凶判定】小吉"}})
            layer_hook(4, ["archive"], {"archive": {"archived_id": 7}})

        class R:
            pass

        r = R()
        r.answer = "【最终吉凶判定】小吉"
        r.nodes = {
            "now": {"day_ganzhi": "甲戌"},
            "evidence": {"results": [{"citation": "《增删卜易》·卷之三·求财章第六十八", "text": "财旺福兴"}]},
            "chart": {"ben_gua": "艮为山"},
            "interpret": {"answer": "【最终吉凶判定】小吉"},
            "archive": {"archived_id": 7},
        }
        r.errors = []
        r.total_ms = 5
        return r


class FakeArchive:
    def __init__(self) -> None:
        from types import SimpleNamespace

        self._rows = [
            SimpleNamespace(
                id=7, session_id="s1", question="问财", ben_gua="艮为山", bian_gua=None,
                palace="艮宫", day_ganzhi="甲戌",
                created_at=__import__("datetime").datetime(2026, 12, 27, 10, 0),
                answer="断语全文", citations_json=["《增删卜易》·卷之三"],
                chart_json={"ben_gua": "艮为山", "palace": "艮宫", "lines": []},
            )
        ]

    def recent(self, limit=10):
        return self._rows[:limit]

    def get(self, rid):
        return next((r for r in self._rows if r.id == rid), None)

    def save(self, record) -> int:
        return 1


class FakeRetriever:
    def search(self, q, k=5, where=None, mode="hybrid"):
        class H:
            pass

        class RC:
            def __init__(self):
                self.citation = "《增删卜易》·卷之三·求财章第六十八"
                self.hit = H()
                self.hit.text = "财爻持世，求财易得。"
                self.hit.similarity = 0.71
                self.hit.metadata = {"is_case": False}

        return [RC() for _ in range(min(k, 2))]


def make_client(agent=None, runner=None, retriever=None):
    import app.main as main_mod
    from app.deps import AppDeps

    class _S:
        zhipu_api_key = "test"

    deps = AppDeps(
        settings=_S(),
        react_agent=agent or FakeReactAgent(),
        skill_runner=runner or FakeSkillRunner(),
        liuyao_skill=type("S", (), {"name": "liuyao_duan", "prompt": "p", "params": {"question": {"required": True}}, "nodes": {}})(),
        session_manager=FakeSessionManager(),
        archive=FakeArchive(),
        retriever=retriever or FakeRetriever(),
    )
    main_mod.app.state.deps = deps  # 预置——lifespan 不触发（TestClient 不 with）
    return TestClient(main_mod.app)


# ---------------------------------------------------------------- health


def test_health():
    with make_client() as c:
        r = c.get("/api/health")
        assert r.status_code == 200 and r.json()["status"] == "ok"


# ---------------------------------------------------------------- chat


def test_chat_round_and_validation():
    agent = FakeReactAgent()
    with make_client(agent=agent) as c:
        r = c.post("/api/chat", json={"message": "你好"})
        assert r.status_code == 200
        d = r.json()
        assert d["answer"] == "测试回答" and d["session_id"]
        assert d["steps"][0]["finish_reason"] == "stop"
        assert agent.calls == ["你好"]
        # 空消息被拒（pydantic 校验）
        r2 = c.post("/api/chat", json={"message": ""})
        assert r2.status_code == 422


# ---------------------------------------------------------------- divination SSE


def test_divination_sse_event_sequence():
    runner = FakeSkillRunner()
    with make_client(runner=runner) as c:
        with c.stream("POST", "/api/divination", json={"question": "近期求财"}) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            events = []
            for line in resp.iter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))
    stages = [e["stage"] for e in events]
    # 分层序：now/evidence 同批（任意先后）→ chart（带盘面）→ interpret → archive → done
    assert set(stages[:2]) == {"now", "evidence"}
    assert stages[2] == "chart"
    chart_event = events[2]
    assert chart_event["chart"]["ben_gua"] == "艮为山"
    assert stages[3] == "interpret" and stages[4] == "archive"
    done = events[-1]
    assert done["stage"] == "done"
    assert "【最终吉凶判定】" in done["answer"]
    assert done["citations"] == ["《增删卜易》·卷之三·求财章第六十八"]
    assert done["divination_id"] == 7
    assert runner.params_seen["question"] == "近期求财"


def test_divination_rejects_short_question():
    with make_client() as c:
        r = c.post("/api/divination", json={"question": "占"})
        assert r.status_code == 422


# ---------------------------------------------------------------- history


def test_history_list_and_detail():
    with make_client() as c:
        r = c.get("/api/history?limit=10")
        assert r.status_code == 200
        rows = r.json()
        assert rows[0]["ben_gua"] == "艮为山" and rows[0]["citations"]
        d = c.get("/api/history/7")
        assert d.status_code == 200 and d.json()["chart"]["palace"] == "艮宫"
        assert c.get("/api/history/999").status_code == 404


# ---------------------------------------------------------------- search


def test_search_with_filters():
    with make_client() as c:
        r = c.get("/api/search", params={"q": "求财之法", "mode": "bm25", "k": 3, "category": "求财"})
        assert r.status_code == 200
        d = r.json()
        assert d["mode"] == "bm25" and len(d["results"]) >= 1
        assert d["results"][0]["citation"].startswith("《增删卜易》")
        # mode 白名单校验
        assert c.get("/api/search", params={"q": "x", "mode": "bogus"}).status_code == 422
