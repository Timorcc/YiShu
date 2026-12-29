"""章节解析测试：fixture 覆盖侦察发现的八种标题变体 + 卦例真/假样本。

断言核心（设计文档三条纪律）：
1. 变体全覆盖：图/又/长逗号/缺第/书名号/零 全部识别；
2. 宁少勿多：交叉引用（同断/注解极明/详X章。）必须排除；
3. 行归属 100%：任何行必须落进章区间，构造即验收。
"""

# fixture：精简版语料（含全部结构形态）。行号=索引+1，与 parser 对齐口径一致。
FIXTURE_LINES = [
    "增删卜易卷之一",                          # 1  卷锚点
    "八卦章第一",                              # 2  标准章
    "乾为父、震为长男。",                       # 3  正文
    "卦象图第二",                              # 4  图类变体
    "乾三连。坤三断。",                         # 5  正文
    "",                                        # 6  空行（归属当前章）
    "八宫图第三",                              # 7  图类
    "四时旺相章第又十五",                       # 8  又编号（原书体例，必须保留）
    "动变生克冲合章第十五",                      # 9  与又十五同号并存
    "面圣书，叩阍献策条陈劾奉章第六十二",         # 10 长标题含逗号
    "《星煞章》第三十三",                        # 11 书名号变体
    "鬼神章一百二",                             # 12 缺"第"变体
    "病源章第一百零一",                          # 13 含"零"变体
    "如辰月戊申日占父近病，得乾为天变天小畜。",     # 14 卦例起点（真）
    "如酉月辛亥日占求财得兑为泽卦。",             # 15 卦例起点（真）
    "午月午日占卦不可。",                        # 16 假卦例（午非天干，不标）
    "巳午月日占卦者。",                          # 17 假卦例（日前是月）
    "身命子孙章同断",                            # 18 交叉引用（非标题）
    "暗动章注解极明。",                          # 19 正文引用（句号结尾）
    "增删卜易卷之二",                            # 20 卷锚点
    "增删卜易卷之二",                            # 21 （重复卷锚点仅用于树构造，不影响）
    "世应章第六",                              # 21 第二卷的章
    "旬空章第二十六",                           # 22
    "生旺墓绝章第又二十六",                      # 23 又编号
    "请看：详空亡论章。",                        # 24 行内引用（排除）
    "官讼章第又八十二",                          # 25 又编号
    "婚姻章第又八十二",                          # 26 同号复用（又八十二×2）
]
FIXTURE = "\n".join(FIXTURE_LINES) + "\n"

from core.corpus.structure import StructureParser, _cn_to_int  # noqa: E402


def parse():
    return StructureParser().parse(FIXTURE)


def test_all_heading_variants_recognized():
    """八种变体全部识别为章标题。"""
    result = parse()
    titles = [c.title for c in result.chapters]
    for expected in (
        "八卦章第一",
        "卦象图第二",
        "八宫图第三",
        "四时旺相章第又十五",
        "动变生克冲合章第十五",
        "面圣书，叩阍献策条陈劾奉章第六十二",
        "《星煞章》第三十三",
        "鬼神章一百二",
        "病源章第一百零一",
        "世应章第六",
        "旬空章第二十六",
        "生旺墓绝章第又二十六",
        "官讼章第又八十二",
        "婚姻章第又八十二",
    ):
        assert expected in titles, f"变体漏识别: {expected}"
    assert result.report.n_chapters == 14


def test_cross_refs_excluded():
    """宁少勿多：交叉引用/句内引用绝不能识别成标题。"""
    result = parse()
    titles = [c.title for c in result.chapters]
    assert "身命子孙章同断" not in titles  # 同断结尾，非数字编号
    assert "暗动章注解极明" not in titles  # 句号结尾
    assert "详空亡论章" not in titles  # 行内引用
    # 排除项应出现在 cross_refs 报告（"同断"）或根本不触发（长行/句中）
    cross_texts = [t for _, t in result.report.cross_refs]
    assert "身命子孙章同断" in cross_texts  # 进报告供人工核对


def test_case_start_detection_true_positives():
    """完整干支的卦例起点被标记；假样本（非干支）不标。"""
    result = parse()
    all_case_lines = {ln for c in result.chapters for ln in c.case_starts}
    assert 14 in all_case_lines  # 辰月戊申日占
    assert 15 in all_case_lines  # 酉月辛亥日占
    assert 16 not in all_case_lines  # 午月午日占（午非天干）
    assert 17 not in all_case_lines  # 巳午月日占（日前是月）
    assert result.report.n_cases == 2


def test_volume_and_juan_assignment():
    """章归属正确卷；卷四终等锚点进卷。"""
    result = parse()
    by_title = {c.title: c for c in result.chapters}
    assert by_title["八卦章第一"].juan == "卷之一"
    assert by_title["世应章第六"].juan == "卷之二"
    assert len(result.volumes) >= 2
    juans = [v.juan for v in result.volumes]
    assert "卷之一" in juans and "卷之二" in juans


def test_line_intervals_closed_and_no_gap():
    """行归属 100%：章区间连续无缝覆盖全部行。"""
    result = parse()
    r = result.report
    assert r.line_coverage == 1.0
    # 区间首尾相接：下一章 start_line = 前一章 end_line + 1
    for prev, cur in zip(result.chapters, result.chapters[1:]):
        assert cur.start_line == prev.end_line + 1


def test_cn_to_int_variants():
    """中文数字解析覆盖全部实测形态。"""
    assert _cn_to_int("一") == 1
    assert _cn_to_int("十") == 10
    assert _cn_to_int("二十六") == 26
    assert _cn_to_int("一百二") == 102
    assert _cn_to_int("一百零一") == 101
    assert _cn_to_int("又十五") == 15  # 剥"又"
    assert _cn_to_int("又八十二") == 82


def test_numbering_gaps_and_dups_reported():
    """缺口与同号进报告（不假设连续性；又体例的同号并存是正常现象）。"""
    result = parse()
    r = result.report
    # base_no 序列：1,2,3,15,15,62,33,102,101,6,26,26,82,82
    # gaps: 4..14 除外还有 16..25 等——断言关键缺口在报告里即可
    assert 4 in r.numbering_gaps and 5 in r.numbering_gaps
    # 同号：15（十五/又十五）、26、82 都该在 dups（又体例正常复用）
    assert set(r.numbering_dups) == {15, 26, 82}
    assert "四时旺相章第又十五" in r.numbering_dups[15]


def test_empty_and_edge_inputs():
    """空文本/无卷锚点输入不炸，行归属仍 100%。"""
    empty = StructureParser().parse("")
    assert empty.chapters == [] and empty.report.line_coverage == 1.0
    no_vol = StructureParser().parse("散落正文，无任何锚点。")
    assert no_vol.chapters == []  # 无标题就无章，正文不丢（无归属需求）
