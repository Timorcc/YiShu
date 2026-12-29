"""引用校验器测试：真实档案回放 + 合成幻觉必须被抓。"""

from core.agent.citation_guard import CitationGuard

# 用真实章名清单构造（加载真 structure.json——离线文件）
GUARD = CitationGuard.from_structure_json()

REAL_TEXTS = [
    "财旺福兴，公私称意。凡占求财，以财为用神，子孙乃生助财爻之元神也。",
    "旬空章第二十六：甲子旬中戌亥空，甲戌旬中申酉空。",
]


# ---------------------------------------------------------------- 出处校验


def test_real_chapter_source_passes():
    report = GUARD.verify("据《增删卜易》·卷之三·求财章第六十八 所断。", REAL_TEXTS)
    sources = [c for c in report.citations_found if c.kind == "source"]
    assert sources and all(c.verified for c in sources)


def test_fabricated_chapter_flagged():
    """合成幻觉：编造章名必须被 warn。"""
    report = GUARD.verify("《增删卜易》·卷之九·飞天遁地章第九百 所云。", REAL_TEXTS)
    bad = report.unverified
    assert bad and any("飞天遁地" in c.claimed for c in bad)
    assert report.verdict == "warn"


def test_chapter_without_juan_still_matches():
    report = GUARD.verify("《增删卜易》旬空章第二十六 有云。", REAL_TEXTS)
    sources = [c for c in report.citations_found if c.kind == "source"]
    assert any(c.verified and "旬空" in c.claimed for c in sources)


def test_other_books_ignored():
    """非《增删卜易》的书名不是本项目校验对象（如《黄金策》）。"""
    report = GUARD.verify("《黄金策》曰：财为养命之源。", REAL_TEXTS)
    sources = [c for c in report.citations_found if c.kind == "source"]
    assert sources == []  # 不抽取、不误报


# ---------------------------------------------------------------- 引文校验


def test_real_quote_passes():
    report = GUARD.verify('古书云“财旺福兴，公私称意” 此为大吉。', REAL_TEXTS)
    quotes = [c for c in report.citations_found if c.kind == "quote"]
    assert quotes and quotes[0].verified
    assert report.verdict == "pass"


def test_fabricated_quote_flagged():
    """合成幻觉：编造引文必须被 warn。"""
    report = GUARD.verify('书云“月满则亏，水满则溢，此乃天道也”。', REAL_TEXTS)
    bad = report.unverified
    assert any(c.kind == "quote" and not c.verified for c in bad)
    assert report.verdict == "warn"


def test_fuzzy_tolerance_allows_minor_rewording():
    """复述轻微改动（≤2 字）不算幻觉。"""
    quote = "财旺福兴，公私皆称意"  # 原文"公私称意"改一字
    report = GUARD.verify(f'“{quote}”为断卦之要。', REAL_TEXTS)
    quotes = [c for c in report.citations_found if c.kind == "quote"]
    assert quotes and quotes[0].verified


def test_short_quotes_skipped():
    """<6 字的引用无校验意义（如卦名引号）——不进 checks 也不报错。"""
    report = GUARD.verify('得“艮为山”卦。', REAL_TEXTS)
    assert report.citations_found == []
    assert report.verdict == "pass"


# ---------------------------------------------------------------- 组合与序列化


def test_mixed_report_json():
    report = GUARD.verify(
        "《增删卜易》·卷之三·求财章第六十八 云“财旺福兴，公私称意”，"
        "又《增删卜易》·卷之一·伪造章第一 说“无中生有之法”。",
        REAL_TEXTS,
    )
    d = report.to_json()
    assert d["n_found"] >= 3
    assert d["n_verified"] < d["n_found"]
    assert d["verdict"] == "warn"
    assert all(set(c) == {"claimed", "kind", "verified", "detail"} for c in d["checks"])


def test_empty_answer():
    report = GUARD.verify("", [])
    assert report.citations_found == [] and report.verdict == "pass"
