"""卜筮正宗结构解析离线测试：四形态标题 + anchor 节 + 重复组 + 归属断言。

fixture 全部取自真实语料的关键行段（小样本快跑），全量对账由
scripts/parse_structure_buzi.py 的守恒校验承担（归属率 100% + 占事行
数对账 + 块边界无重叠）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.corpus.structure_buzi import BuziStructureParser

sys.path.insert(0, str(Path(__file__).resolve().parent))


def parse(text: str):
    return BuziStructureParser().parse(text)


# ---------------------------------------------------------------- fixture：五大块最小样本（取自真实语料行段）


FIXTURE = """卜筮正宗凡例
一．卜筮一道导愚解惑教人趋吉避凶。
二．自鬼谷以钱代蓍，而易之道一变。
启蒙节要\t六十花甲纳音歌
甲子乙丑海中金。
安世应诀
八卦之首世六当。
十八论
用神分类定例第一
以财为用。
用神问答第三
问用神之取舍。
原忌仇神论第四
原神者生用神之神也。
飞神正论第五
飞神有六。
伏神正传第六
凡卦既有伏神。
四生逐位论第六
四生逐位者。
月破论第九
月破者。
卦有验不验论第十八
如卜者不审其本来之心。
辟增删卜易之谬
王洪绪先生之驳谬者也。
辨六爻诸占之谬
天玄赋以六爻定诸占之例。
黄金策总断千金赋直解
动静阴阳，反复迁变。
天时
天道杳冥，岂可度思夫旱潦。
求财
居货曰贾，行货曰商。
出行
人非富贵，焉能坐享荣华。
求名
书读五车，固欲致身于廓廊。
求财
居货曰贾，行货曰商，第二遍录入版本。
十八问答附占验
第一问：\t三传克用何解？
答曰：以生克断之。
占事\t占伯父何日回？\t\t占事\t占流年
卦名\t火山旅之艮为山\t\t卦名\t艮为山
"""


def test_five_blocks_and_no_overlap():
    r = parse(FIXTURE)
    blocks = {b.name: (b.start_line, b.end_line) for b in r.blocks}
    assert list(blocks) == ["凡例", "启蒙节要", "十八论", "辟谬", "黄金策直解", "十八问答"]
    names = list(blocks)
    for a, b in zip(names, names[1:]):
        assert blocks[a][1] < blocks[b][0], f"块重叠：{a} 与 {b}"


def test_four_heading_kinds():
    r = parse(FIXTURE)
    kinds = {s.kind for s in r.sections}
    assert {"lun", "pimiu", "huangjin", "wen", "anchor"} <= kinds
    lun = [s for s in r.sections if s.kind == "lun"]
    assert any(s.title == "用神分类定例第一" for s in lun)
    assert any(s.title.startswith("辟增删卜易之谬") for s in r.sections if s.kind == "pimiu")
    assert any(s.title == "天时" for s in r.sections if s.kind == "huangjin")
    wen = [s for s in r.sections if s.kind == "wen"]
    assert wen[0].display_no == "一" and wen[0].base_no == 1


def test_double_number_six_reported():
    r = parse(FIXTURE)
    assert 6 in r.report.numbering_dups
    assert set(r.report.numbering_dups[6]) == {"伏神正传第六", "四生逐位论第六"}
    # 缺口报告（fixture 里缺 2/8/12~17——十八论口径）
    for gap in ["第2", "第8"]:
        assert gap in r.report.numbering_gaps


def test_dup_group_marks_repeated_huangjin_segments():
    r = parse(FIXTURE)
    qiucai = [s for s in r.sections if s.title == "求财"]
    assert len(qiucai) == 2
    assert qiucai[0].dup_group == "求财" == qiucai[1].dup_group
    assert ("求财", qiucai[0].start_line, qiucai[1].start_line) in r.report.dup_pairs
    # 只出现一遍的分篇不标组
    tianshi = [s for s in r.sections if s.title == "天时"]
    assert len(tianshi) == 1 and tianshi[0].dup_group is None


def test_anchor_section_carries_qianjinfu():
    """黄金策锚行到首个分篇之间 = anchor 节（千金赋正文归属）。"""
    r = parse(FIXTURE)
    anchor = [s for s in r.sections if s.kind == "anchor" and s.block == "黄金策直解"][0]
    assert anchor.start_line < anchor.end_line  # 承载了千金赋正文（非零行区间）
    tianshi = [s for s in r.sections if s.kind == "huangjin"][0]
    assert anchor.end_line == tianshi.start_line - 1


def test_full_line_coverage():
    """行归属率按构造 100%——首节头回拉 + 各节区间衔接。"""
    r = parse(FIXTURE)
    assert r.report.line_coverage == 1.0


def test_case_start_marked_in_wen_block():
    r = parse(FIXTURE)
    wen_anchor = [s for s in r.sections if s.block == "十八问答" and s.kind == "wen"][0]
    assert wen_anchor.case_starts  # 占事\t 行被标进问答节
    # fixture 里卦例表格首行是"占事\t…"（同行含两个占事字段——真实语料
    # 是并列双卦例表），起点按行计 = 1 行
    assert r.report.n_cases == 1
