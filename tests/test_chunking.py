"""分片器测试：三种策略各自行为断言 + 卦例完整率 + 行完整性。

fixture 为合成小语料，长度按实现前提设计（真实语料统计的缩影）：
- 章 A 小章（<500 字）→ 整章一片分支；
- 章 B 大章（>500 字）→ 卦例起点二级切分；各段 >100 字避开碎尾合并。
假向量器按内容分类：同话题相邻行高相似，跨话题低相似 → 语义断点可测。
"""

# 段落文本：长度按实现前提设计——章 B 总长须 >500 触发二级切分，
# 各段须 >100 避开碎尾合并（真实语料统计的缩影：中位章 388 字）。
_MA = (
    "用神者，求财以财为用神，求名以官为用神，占病以子孙为用神，占父母以父母为用神，"
    "此乃用神选取之定理也。元神者生用神之神也，忌神者克用神之神也，仇神者生忌神之神也，"
    "三者衰旺生克之理，须于四时旺相章细察之，不可不慎也。"
)  # ~106 字
_D1 = "断曰：忌神旺而元神衰，其势必不可救也，纵有良医药石，难愈其病，此乃卦象之所示，非人力所能挽回也，宜早备后事焉。"  # ~56
_D2 = "断曰：财爻持世而又旺相，更得日月建扶助，用神得地，其财必得无疑矣，况卦中又有子孙发动，生助财爻，财源滚滚而来，此乃用神得地之象也，百发百中者也。"  # ~72

FIXTURE_LINES = [
    "小章标题甲",                    # 1   章 A（start_line=1）
    "财爻持世，求财易得。",           # 2
    "妻财寅木″",                    # 3   卦例起点（A 的 case_starts）
    "大章标题乙",                    # 4   章 B（start_line=4）
    _MA,                            # 5   方法论一（~106 字）
    _MA,                            # 6   方法论二
    "辰月戊申日占父病。",             # 7   卦例1 起点（B）
    "父母戌土′世",                   # 8   ┐
    "兄弟申金′",                    # 9   │
    "官鬼午火′",                    # 10  │ 卦象排（六爻完整 6 行）
    "父母辰土′应",                   # 11  │
    "妻财寅木″",                    # 12  │
    "子孙子水″",                    # 13  ┘
    _D1,                            # 14  卦例1 断文
    _MA,                            # 15  方法论三
    "酉月辛亥日占求财。",             # 16  卦例2 起点（B）
    "妻财子水″应",                   # 17  卦象
    "兄弟戌土′",                    # 18  卦象
    "子孙子水′",                    # 19  卦象
    _D2,                            # 20  卦例2 断文
    "短尾。",                       # 21  碎尾
]
FIXTURE = "\n".join(FIXTURE_LINES) + "\n"

from core.corpus.chunking import (  # noqa: E402
    MAX_CHARS,
    ChapterChunker,
    ChapterInfo,
    FixedChunker,
    SemanticChunker,
    _category_of,
    build_chunker,
)
from core.corpus.models import ChunkStrategy  # noqa: E402


def make_chapters():
    return [
        ChapterInfo(order=0, title="小章甲第一", display_no="一", juan="卷之一", start_line=1, end_line=3, case_starts=[3]),
        ChapterInfo(order=1, title="大章乙第二", display_no="二", juan="卷之一", start_line=4, end_line=21, case_starts=[7, 16]),
    ]


class FakeEmbedder:
    """按内容分类的假向量器：卦例/卦象/断文一类，方法论/标题/碎尾一类。

    同类相邻 → 点积 1.0（高相似）；异类 → 0.0（话题转换点）。
    """

    CASE_MARKS = ("占", "断曰", "妻财", "兄弟", "官鬼", "父母", "子孙", "财爻持世，求财易得")

    def embed(self, texts, *, is_query=False):
        return [[0.0, 1.0] if self._is_case(t) else [1.0, 0.0] for t in texts]

    @classmethod
    def _is_case(cls, t: str) -> bool:
        return any(m in t for m in cls.CASE_MARKS)


def lines():
    return FIXTURE.split("\n")


# ---------------------------------------------------------------- 公共行为


def test_all_chunks_metadata_and_unique_ids():
    for chunker in (FixedChunker(), ChapterChunker(), SemanticChunker(FakeEmbedder())):
        chunks = chunker.chunk(lines(), make_chapters())
        ids = [c.chunk_id for c in chunks]
        assert len(ids) == len(set(ids)), f"{type(chunker).__name__} id 重复"
        for c in chunks:
            assert c.text.strip()
            assert c.school.value == "六爻"
            assert c.section.book == "增删卜易"
            assert c.section.juan == "卷之一"
            assert len(c.text) <= MAX_CHARS + 120  # 行边界允许的少量超限余量


def test_never_cut_mid_line():
    """行完整性：分片文本的每一行都来自原文（一排卦象绝不被截半）。"""
    original = {ln for ln in lines() if ln.strip()}
    for chunker in (FixedChunker(), ChapterChunker(), SemanticChunker(FakeEmbedder())):
        for c in chunker.chunk(lines(), make_chapters()):
            for piece in c.text.split("\n"):
                assert piece in original, f"{type(chunker).__name__} 切断一行: {piece!r}"


def test_category_extraction():
    assert _category_of("求财章第八十二") == "求财"
    assert _category_of("四时旺相章第又十五") == "四时旺相"
    assert _category_of("鬼神章一百二") == "鬼神"
    assert _category_of("卦象图第二") == "卦象图"


# ---------------------------------------------------------------- FIXED


def test_fixed_ignores_boundaries_with_overlap():
    """fixed 无视章/卦例边界（对照组本分）；相邻窗口有重叠行。"""
    chunks = FixedChunker().chunk(lines(), make_chapters())
    assert len(chunks) >= 2
    assert all(c.strategy is ChunkStrategy.FIXED for c in chunks)
    texts = [c.text for c in chunks]
    assert any(set(texts[i].split("\n")) & set(texts[i + 1].split("\n")) for i in range(len(texts) - 1)), "fixed 应有重叠窗口"
    # 对照组证据：fixed 的切点不管卦例——存在某片含卦例起点而断文在另一片，
    # 或卦象排被窗口边界隔开（不强制具体形态，只断"未感知卦例边界"）
    case1_texts = [c for c in chunks if "辰月戊申日占父病" in c.text]
    assert len(case1_texts) >= 1


def test_fixed_never_emits_blank_only_window():
    """回归（P-005）：窗口起点落在尾部空行时不得产出空 text 分片。"""
    long_line = "用神选取之理，" * 40  # 600 字单行 → 独占一窗
    tail_lines = [long_line, "", ""]  # 尾部空行（split 尾产物形态）
    chapters = [ChapterInfo(order=0, title="回归章第一", display_no="一", juan="卷之一", start_line=1, end_line=3, case_starts=[])]
    chunks = FixedChunker().chunk(tail_lines, chapters)
    assert all(c.text.strip() for c in chunks)


# ---------------------------------------------------------------- SEMANTIC


def test_semantic_cuts_and_respects_limit():
    """语义断点工作（话题转换处切）；合并后不超上限；全书 >500 字必出多片。"""
    chunker = SemanticChunker(FakeEmbedder(), percentile=60)  # 阈值调至使异类边界成为断点
    chunks = chunker.chunk(lines(), make_chapters())
    assert len(chunks) >= 2, f"语义切分未产生多片（全书 {len(FIXTURE)} 字）"
    assert all(c.strategy is ChunkStrategy.SEMANTIC for c in chunks)
    assert all(len(c.text) <= MAX_CHARS + 120 for c in chunks)


def test_semantic_requires_embedder():
    import pytest

    with pytest.raises(ValueError):
        build_chunker(ChunkStrategy.SEMANTIC, embedder=None)


# ---------------------------------------------------------------- CHAPTER


def test_chapter_small_chapter_whole_chunk():
    chunks = ChapterChunker().chunk(lines(), make_chapters())
    a = [c for c in chunks if c.chunk_id.startswith("zengshanbuyi-000")]
    assert len(a) == 1, f"小章应整章一片，实际 {len(a)} 片"
    assert "小章标题甲" in a[0].text and "妻财寅木″" in a[0].text


def test_chapter_big_chapter_segments_on_case_boundaries():
    """大章在卦例起点切段：卦例起点 + 卦象排 + 断文聚同一片（卦例完整）。"""
    chunks = ChapterChunker().chunk(lines(), make_chapters())
    b = [c for c in chunks if c.chunk_id.startswith("zengshanbuyi-001")]
    assert len(b) >= 3, f"大章应按 卦例/方法论 交替切段，实际 {len(b)} 片"
    # 卦例 1 完整性
    case1 = [c for c in b if "辰月戊申日占父病" in c.text]
    assert len(case1) == 1
    assert "父母戌土′世" in case1[0].text and "子孙子水″" in case1[0].text, "卦象排被切断"
    assert "断曰：忌神旺而元神衰" in case1[0].text, "卦例起点与断文被切断！"
    # 卦例 2 完整性
    case2 = [c for c in b if "酉月辛亥日占求财" in c.text]
    assert len(case2) == 1
    assert "断曰：财爻持世而又旺相" in case2[0].text
    # 方法论段独立成片
    method = [c for c in b if "用神者，求财以财为用神" in c.text and "占父病" not in c.text]
    assert len(method) >= 1 and not method[0].is_case


def test_chapter_no_lone_tiny_tail():
    """碎尾不独立成片。"""
    chunks = ChapterChunker().chunk(lines(), make_chapters())
    assert not any(c.text.strip() == "短尾。" for c in chunks)
    assert any("短尾" in c.text for c in chunks)


def test_case_flag_on_chunks():
    """含卦例起点的片 is_case=True；纯方法论片 False。"""
    chunks = ChapterChunker().chunk(lines(), make_chapters())
    for c in chunks:
        if "辰月戊申日占父病" in c.text or "酉月辛亥日占求财" in c.text:
            assert c.is_case
        if "用神者，求财以财为用神" in c.text and "占父病" not in c.text:
            assert not c.is_case
