"""工具注册表：ToolSpec 声明 + 名称分发 + 异常收口（阶段3 · 模块2）。

设计文档：docs/模块设计/12-工具注册表tools.md。

核心思想（项目内第三次"依赖倒置"）：
- react.py（下模块）只认 ToolRegistry.execute(name, args)——循环不认识
  任何具体工具，工具增删改不影响循环逻辑（阶段5 Skill 化的地基）；
- 工具函数保持纯函数（阶段2 属性保留到 Agent 层），协议适配
  （结果 JSON 化）在注册表做；
- 异常不穿透循环：未知工具/参数缺字段/执行异常一律 {"error": …}
  结构化 JSON 回传——模型看到错误会在协议内自我纠正（换参数重试
  或放弃），循环永不因工具崩溃。

三个默认工具（阶段1/2 产出的兑现，全部走既有门面）：
- get_current_time：六爻 ganzhi/lunar 组合——在线摇卦的时间源；
- cast_liuyao：installer + caster——盘面契约即模型可读的返回值；
- search_corpus：Retriever 门面——citation 引用出处是幻觉红线的数据源。
"""

import json
import traceback
from collections.abc import Callable
from datetime import date
from typing import Any

from core.agent.llm import ToolSpec
from core.divination.liuyao import ganzhi as gz
from core.divination.liuyao import lunar as lu
from core.divination.liuyao.caster import cast_coins, parse_manual
from core.divination.liuyao.installer import install

ToolFn = Callable[[dict[str, Any]], "str | dict[str, Any]"]


class ToolRegistry:
    """spec 声明给模型看；execute 给循环用。"""

    def __init__(self) -> None:
        self._specs: dict[str, ToolSpec] = {}
        self._fns: dict[str, ToolFn] = {}

    def register(self, spec: ToolSpec, fn: ToolFn) -> None:
        if spec.name in self._specs:
            raise ValueError(f"工具重名: {spec.name}")
        self._specs[spec.name] = spec
        self._fns[spec.name] = fn

    def specs(self) -> list[ToolSpec]:
        """→ llm.chat(tools=…) 的声明列表。"""
        return list(self._specs.values())

    def execute(self, name: str, arguments: dict) -> str:
        """执行工具 → JSON 字符串。任何失败都返回 {"error": …}，
        绝不抛异常穿透到 ReAct 循环。"""
        fn = self._fns.get(name)
        if fn is None:
            return json.dumps({"error": f"未知工具: {name}，可用: {sorted(self._fns)}"}, ensure_ascii=False)
        try:
            result = fn(arguments or {})
        except Exception as exc:  # noqa: BLE001 —— 收口一切异常是本层职责
            tb_last = traceback.format_exc().strip().splitlines()[-1]
            return json.dumps({"error": f"工具执行失败: {exc}", "detail": tb_last[:200]}, ensure_ascii=False)
        if isinstance(result, str):
            return result
        return json.dumps(result, ensure_ascii=False)

    @property
    def names(self) -> list[str]:
        return list(self._specs)


# ---------------------------------------------------------------- 默认三工具

_GET_TIME_SPEC = ToolSpec(
    name="get_current_time",
    description="获取今天的公历日期、日干支、月建、旬空与农历日期。在线摇卦前应先调用本工具取时间。",
    parameters={"type": "object", "properties": {}},
)


def _now() -> date:
    return date.today()


def make_get_current_time() -> tuple[ToolSpec, ToolFn]:
    def fn(_: dict) -> dict:
        today = _now()
        day_gz = gz.day_ganzhi(today)
        return {
            "date": str(today),
            "day_ganzhi": day_gz,
            "month_branch": gz.month_branch(today),
            "xun_void": list(gz.xun_void_from_day(day_gz)),
            "lunar": lu.lunar_date_cn(today),
        }

    return _GET_TIME_SPEC, fn


_CAST_SPEC = ToolSpec(
    name="cast_liuyao",
    description=(
        "六爻排盘。两种方式二选一："
        '① 手动：{"coins": ["单/拆/重/交" ×6，初爻到上爻], "day_ganzhi": "干支如甲戌", "month": "月支如子"}；'
        '② 在线摇卦：{"auto": true}（自动取当前时间并随机掷三次铜钱×六次）。'
        "返回完整卦盘：卦名/宫/世应/六爻六亲六神/旬空与原书同构排版。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "coins": {"type": "array", "items": {"type": "string"}, "description": "六掷状态，初爻→上爻，值：单(少阳)/拆(少阴)/重(老阳动)/交(老阴动)"},
            "date": {"type": "string", "description": "起卦公历日期 YYYY-MM-DD（手动方式给这个即可，内部换算日干支与月建）"},
            "day_ganzhi": {"type": "string", "description": "日干支直达，如 甲戌（复盘口径，与 date 二选一）"},
            "month": {"type": "string", "description": "月建地支，如 子。可选"},
            "auto": {"type": "boolean", "description": "true=在线摇卦（随机六掷+当前时间）"},
        },
    },
)


def make_cast_liuyao(rng=None) -> tuple[ToolSpec, ToolFn]:
    def fn(args: dict) -> dict:
        # P-013：auto 来自模板替换/LLM 参数，是字符串 "true"/"false"——
        # Python 非空字符串恒真，"false" 陷阱必须规范化后再判断。
        auto = str(args.get("auto", "")).strip().lower() == "true"
        if auto:
            coins = cast_coins(rng)
            today = _now()
            day_gz = gz.day_ganzhi(today)
            month = gz.month_branch(today)
        else:
            coins = parse_manual(list(args["coins"]))  # KeyError → error 收口
            # 时间二选一：date（公历 YYYY-MM-DD，前端表单场景）或 day_ganzhi
            # （干支直达，复盘口径）。date 内部换算干支，顺带月建。
            if args.get("date"):
                d = date.fromisoformat(str(args["date"]))
                day_gz = gz.day_ganzhi(d)
                month = args.get("month") or gz.month_branch(d)
            else:
                # P-016：两者都不给 = 复盘静盘（install 明确支持 day_ganzhi=None，
                # 六神/旬空留空）。原 args["day_ganzhi"] 裸取在"仅六掷无时间"
                # 时 KeyError——前端强制选日期掩盖了这条潜伏路径。
                day_gz = args.get("day_ganzhi")
                if day_gz:
                    gz.ganzhi_index(day_gz)  # 非法干支名 → ValueError 收口
                month = args.get("month")
        chart = install(coins, day_ganzhi=day_gz, month=month)
        payload = chart.model_dump()
        payload["book_layout"] = chart.book_layout()  # 原书同构排版（模型可直引）
        payload["summary"] = chart.summary()
        return payload

    return _CAST_SPEC, fn


_SEARCH_SPEC = ToolSpec(
    name="search_corpus",
    description=(
        "检索《增删卜易》原文。返回带出处的原文片段（citation + text）——"
        "断卦引用必须来自本工具结果，不得凭记忆编造。"
        "mode: hybrid(默认，通用)/bm25(卦名、干支等专名精查)/vector(口语化改写)。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "检索问题，如：财爻持世求财易得否"},
            "mode": {"type": "string", "enum": ["vector", "bm25", "hybrid"], "description": "默认 hybrid"},
            "k": {"type": "integer", "description": "top-k，默认 5"},
            "category": {"type": "string", "description": "事类过滤，如 求财/婚姻/疾病"},
            "is_case": {"type": "boolean", "description": "true=只搜卦例"},
        },
        "required": ["query"],
    },
)


def make_search_corpus(retriever_factory: Callable[[], Any]) -> tuple[ToolSpec, ToolFn]:
    """retriever_factory：返回带 search(query,k,where,mode) 的对象——
    生产传真实 Retriever，测试传假实现（依赖注入，与 build_embedder 同款）。"""

    def fn(args: dict) -> dict:
        retriever = retriever_factory()
        where: dict = {}
        if args.get("category"):
            where["category"] = args["category"]
        if args.get("is_case"):
            where["is_case"] = True
        results = retriever.search(
            args["query"],
            k=int(args.get("k", 5)),
            where=where or None,
            mode=args.get("mode", "hybrid"),
        )
        return {
            "mode": args.get("mode", "hybrid"),
            "k": int(args.get("k", 5)),
            "results": [
                {
                    "citation": rc.citation,
                    "text": rc.hit.text,
                    "similarity": rc.hit.similarity,
                    "is_case": rc.hit.metadata.get("is_case", False),
                }
                for rc in results
            ],
        }

    return _SEARCH_SPEC, fn


def build_default_registry(settings) -> ToolRegistry:
    """工厂链装配三件套（与 build_embedder/build_vector_store 同款模式）。

    search 的 retriever 懒构造：注册时不建 BM25 索引/不加载 embedding
    模型，首次检索才就绪（CLI/评估场景可只 import 不触发）。
    """
    from core.corpus.models import ChunkStrategy
    from core.rag.embeddings import build_embedder
    from core.rag.retriever import Retriever
    from core.rag.vector_store import build_vector_store

    registry = ToolRegistry()
    spec, fn = make_get_current_time()
    registry.register(spec, fn)
    spec, fn = make_cast_liuyao()
    registry.register(spec, fn)

    holder: dict = {}

    def retriever_factory():
        if "r" not in holder:
            store = build_vector_store(settings, ChunkStrategy.CHAPTER)  # 阶段1 评估结论：chapter 最优
            holder["r"] = Retriever(build_embedder(settings), store)
        return holder["r"]

    spec, fn = make_search_corpus(retriever_factory)
    registry.register(spec, fn)
    return registry
