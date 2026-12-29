"""工具注册表测试：三工具行为 + 分发/收口路径（全离线）。

手法复用：cast_liuyao 用黄金卦例口径断言盘面；search_corpus 用假
Retriever（不依赖 Chroma/bge——工具层只测包装逻辑，检索本身有 #6 的测试）。
"""

import json
import random
from datetime import date

from core.agent.tools import (
    ToolRegistry,
    build_default_registry,
    make_cast_liuyao,
    make_get_current_time,
    make_search_corpus,
)


# ---------------------------------------------------------------- 注册表本身


def test_unknown_tool_returns_error_not_raise():
    reg = ToolRegistry()
    out = json.loads(reg.execute("nope", {}))
    assert "error" in out and "未知工具" in out["error"]


def test_duplicate_register_rejected():
    reg = ToolRegistry()
    spec, fn = make_get_current_time()
    reg.register(spec, fn)
    try:
        reg.register(spec, fn)
        assert False, "重名应拒绝"
    except ValueError:
        pass


def test_exception_contained_as_error():
    """执行异常收口为 {"error": …}，绝不穿透。"""
    reg = ToolRegistry()
    from core.agent.llm import ToolSpec

    def boom(_: dict) -> dict:
        raise RuntimeError("炸了")

    reg.register(ToolSpec(name="boom", description="x", parameters={}), boom)
    out = json.loads(reg.execute("boom", {}))
    assert "error" in out and "炸了" in out["error"] and "detail" in out


def test_dict_result_auto_dumps():
    reg = ToolRegistry()
    from core.agent.llm import ToolSpec

    reg.register(ToolSpec(name="ok", description="x", parameters={}), lambda a: {"a": 1})
    assert json.loads(reg.execute("ok", {})) == {"a": 1}


# ---------------------------------------------------------------- get_current_time


def test_get_current_time_fields(monkeypatch):
    spec, fn = make_get_current_time()
    monkeypatch.setattr("core.agent.tools._now", lambda: date(2026, 12, 26))
    out = fn({})
    assert out["date"] == "2026-12-26"
    assert out["day_ganzhi"] == "甲戌"
    assert out["month_branch"] == "子"
    assert out["xun_void"] == ["申", "酉"]
    assert "冬月十八" in out["lunar"]


# ---------------------------------------------------------------- cast_liuyao


def test_cast_liuyao_manual_golden():
    """黄金卦例口径：艮为山六掷 + 癸亥日 → 世6应3、子丑空。"""
    spec, fn = make_cast_liuyao()
    out = fn({"coins": ["拆", "拆", "单", "拆", "拆", "单"], "day_ganzhi": "癸亥", "month": "未"})
    assert out["ben_gua"] == "艮为山"
    assert out["palace"] == "艮宫" and out["palace_element"] == "土"
    assert out["xun_void"] == ("子", "丑")
    shi = [ln["position"] for ln in out["lines"] if ln["is_shi"]]
    assert shi == [6]
    # 原书同构排版包含六亲+爻符
    assert any("官鬼寅木′" in x for x in out["book_layout"])


def test_cast_liuyao_auto_seeded():
    """auto 模式注 rng 可复现；时间取当前（字段齐全）。"""
    spec, fn = make_cast_liuyao(rng=random.Random(42))
    out = fn({"auto": True})
    assert out["ben_gua"]  # 掷出某卦
    assert out["day_ganzhi"]  # 自动时间入盘
    assert out["xun_void"]


def test_cast_liuyao_errors_contained():
    """非法输入 → ValueError，经注册表收口为 error（不替模型猜）。"""
    spec, fn = make_cast_liuyao()
    reg = ToolRegistry()
    reg.register(spec, fn)
    out = json.loads(reg.execute("cast_liuyao", {"coins": ["拆"], "day_ganzhi": "甲子"}))
    assert "error" in out  # 非六掷
    out = json.loads(reg.execute("cast_liuyao", {"coins": ["单"] * 6, "day_ganzhi": "不合法"}))
    assert "error" in out  # 非法干支
    # P-016 回归：仅六掷无时间 = 复盘静盘（不再 KeyError）——六神/旬空留空
    out = json.loads(reg.execute("cast_liuyao", {"coins": ["单"] * 6}))
    assert "error" not in out
    assert out["ben_gua"] == "乾为天"
    assert out["day_ganzhi"] is None and out["xun_void"] is None
    assert all(ln["spirit"] is None for ln in out["lines"])


# ---------------------------------------------------------------- search_corpus


class FakeRetriever:
    """假检索器：返回可预期的 RetrievedChunk 形态。"""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def search(self, query, k=5, where=None, mode="hybrid"):
        self.calls.append((query, k, where, mode))

        class H:
            pass

        class RC:
            def __init__(self):
                self.citation = "《增删卜易》·卷之三·求财章第六十八"
                self.hit = H()
                self.hit.text = "财爻持世，求财易得。"
                self.hit.similarity = 0.71
                self.hit.metadata = {"is_case": False}

        return [RC() for _ in range(2)]


def test_search_corpus_wraps_retriever():
    fake = FakeRetriever()
    spec, fn = make_search_corpus(lambda: fake)
    out = fn({"query": "求财之法", "k": 3, "category": "求财"})
    assert out["k"] == 3 and len(out["results"]) == 2
    r0 = out["results"][0]
    assert r0["citation"].startswith("《增删卜易》") and r0["text"] == "财爻持世，求财易得。"
    # 参数透传：k/where/mode 默认
    assert fake.calls[0] == ("求财之法", 3, {"category": "求财"}, "hybrid")


def test_search_corpus_mode_passthrough():
    fake = FakeRetriever()
    spec, fn = make_search_corpus(lambda: fake)
    fn({"query": "泽地萃卦", "mode": "bm25", "is_case": True})
    assert fake.calls[0][3] == "bm25"
    assert fake.calls[0][2] == {"is_case": True}


def test_search_corpus_missing_query_contained():
    fake = FakeRetriever()
    spec, fn = make_search_corpus(lambda: fake)
    reg = ToolRegistry()
    reg.register(spec, fn)
    out = json.loads(reg.execute("search_corpus", {}))
    assert "error" in out  # 缺 query → KeyError 收口


# ---------------------------------------------------------------- 工厂装配


def test_cast_liyao_auto_flag_string_normalization():
    """回归（P-013）：auto 参数来自模板/LLM 是字符串——"false" 是 truthy，
    必须规范化后判断，否则手动模式静默走 auto 分支（用户日期失效）。"""
    spec, fn = make_cast_liuyao(rng=random.Random(1))
    # 字符串 "false" 必须走手动分支（读 date 而非当前时间）
    out = fn({"coins": ["拆"] * 6, "date": "2026-12-26", "auto": "false"})
    assert out["day_ganzhi"] == "甲戌"  # date=12-26 的干支，不是"今天"
    # 字符串 "true" 走 auto（当前时间）
    out2 = fn({"auto": "true"})
    assert out2["ben_gua"] and out2["xun_void"]
    # 各种脏形态都归一：缺失/空串/"False"/带空格
    fn3 = make_cast_liuyao(rng=random.Random(2))[1]
    assert fn3({"coins": ["单"] * 6, "date": "2026-12-26"})["day_ganzhi"] == "甲戌"
    assert fn3({"coins": ["单"] * 6, "date": "2026-12-26", "auto": "False"})["day_ganzhi"] == "甲戌"
    assert fn3({"coins": ["单"] * 6, "date": "2026-12-26", "auto": " false "})["day_ganzhi"] == "甲戌"


def test_build_default_registry_specs():
    from core.config import Settings

    reg = build_default_registry(Settings())
    assert reg.names == ["get_current_time", "cast_liuyao", "search_corpus"]
    # spec 可直接喂 llm.chat（name/description/parameters 齐全）
    for s in reg.specs():
        assert s.name and s.description and s.parameters is not None
