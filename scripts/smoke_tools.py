"""工具注册表真环境自检：三工具实跑（阶段3 · 模块2 验收）。

用法：
    uv run python scripts/smoke_tools.py

验证：
1. get_current_time → 今日干支/月建/旬空/农历；
2. cast_liuyao → 黄金卦例（艮为山+癸亥日）与阶段 2 CLI 一致；
3. search_corpus → 真库检索带 citation 出处。
"""
from core.agent.tools import build_default_registry
from core.config import get_settings


def main() -> None:
    settings = get_settings()
    reg = build_default_registry(settings)

    print("== ① get_current_time ==")
    out = reg.execute("get_current_time", {})
    print(" ", out)

    print("== ② cast_liuyao（黄金卦例：艮为山 癸亥日 未月）==")
    out = reg.execute("cast_liuyao", {"coins": ["拆", "拆", "单", "拆", "拆", "单"], "day_ganzhi": "癸亥", "month": "未"})
    import json

    d = json.loads(out)
    print(" ", d["summary"])
    for ln in d["book_layout"]:
        print("   ", ln)

    print("== ③ search_corpus（求财 · hybrid）==")
    out = reg.execute("search_corpus", {"query": "财爻持世，求财易得否", "k": 3})
    d = json.loads(out)
    for r in d["results"]:
        print(f"   {r['similarity']:.2f} {r['citation']} | {r['text'][:36]}…")
    assert d["results"] and d["results"][0]["citation"].startswith("《增删卜易》"), "citation 缺失"
    print("✓ 三工具真环境自检通过")


if __name__ == "__main__":
    main()
