"""六爻排盘测试：表完整性 / 干支历法 / 农历转换 / 语料卦例黄金断言。

黄金测试集 = 原书卦例（语料即规范）：install 输出必须逐爻复现原书盘面。
已知语料转录偏差（按标准规则实现，见 docs/问题记录.md P-010）：
- 剥变观卦例的六神 勾陈/螣蛇 被转录对调——按六神章自身表格的标准规则断言；
- 八宫章个别卦名 OCR 错（"泽山咸"误作"泽山蹇"）——tables 用正名，由卦例背书。
"""

import random
from datetime import date

import pytest

from core.divination.liuyao import ganzhi as gz
from core.divination.liuyao import lunar as lu
from core.divination.liuyao import tables as tb
from core.divination.liuyao.caster import cast_coins, parse_manual, throw_once
from core.divination.liuyao.installer import install, install_from_gua_name
from core.divination.liuyao.models import Coin, HexagramChart

# ================================================================ 表完整性


def test_tables_64_hexagrams_unique_and_complete():
    assert len(tb.HEX_BY_NAME) == 64
    assert len(tb.HEX_BY_PATTERN) == 64
    for palace, names in tb.PALACE_HEXAGRAM_NAMES.items():
        assert len(names) == 8
        assert all(n in tb.HEX_BY_NAME for n in names), f"{palace} 宫有未知卦名"


def test_tables_palace_membership():
    """每宫 8 卦的属宫与京房序正确（抽查）：剥在乾宫五世、大有归魂、晋游魂。"""
    assert tb.HEX_BY_NAME["山地剥"]["palace"] == "乾"
    assert tb.HEX_BY_NAME["山地剥"]["seq_name"] == "五世"
    assert tb.HEX_BY_NAME["火天大有"]["seq_name"] == "归魂"
    assert tb.HEX_BY_NAME["火地晋"]["seq_name"] == "游魂"
    assert tb.HEX_BY_NAME["天风姤"]["palace"] == "乾"
    assert tb.HEX_BY_NAME["泽火革"]["palace"] == "坎"


def test_shi_positions_match_corpus():
    """世应位与原书世应章原文一致：乾世六/姤世初/遁世二/否世三/观世四/剥世五/晋世四/大有世三。"""
    expect = {"乾为天": 6, "天风姤": 1, "天山遁": 2, "天地否": 3, "风地观": 4, "山地剥": 5, "火地晋": 4, "火天大有": 3}
    for name, shi in expect.items():
        assert tb.HEX_BY_NAME[name]["shi_pos"] == shi, name


def test_liuqin_matches_corpus_song():
    """六亲歌章原文抽查：乾兑宫金——土父木财火鬼水子。"""
    assert tb.liuqin("金", "土") == "父母"
    assert tb.liuqin("金", "木") == "妻财"
    assert tb.liuqin("金", "火") == "官鬼"
    assert tb.liuqin("金", "水") == "子孙"
    assert tb.liuqin("金", "金") == "兄弟"


def test_najia_dry_run_qian():
    """乾为天纳甲（浑天甲子章）：内甲子/甲寅/甲辰，外壬午/壬申/壬戌。"""
    hexa = tb.hexagram_by_name("乾为天")
    assert [tb.najia_at(hexa, p) for p in range(1, 7)] == [
        ("甲", "子"), ("甲", "寅"), ("甲", "辰"), ("壬", "午"), ("壬", "申"), ("壬", "戌"),
    ]


def test_six_spirits_standard_order():
    """六神起法（六神章表口径）：甲乙青龙起、戊勾陈起、庚辛白虎起、壬癸玄武起。"""
    assert tb.spirit_for("甲", 1) == "青龙"
    assert tb.spirit_for("乙", 1) == "青龙"
    assert tb.spirit_for("丙", 1) == "朱雀"
    assert tb.spirit_for("戊", 1) == "勾陈"
    assert tb.spirit_for("己", 1) == "螣蛇"
    assert tb.spirit_for("庚", 1) == "白虎"
    assert tb.spirit_for("辛", 1) == "白虎"
    assert tb.spirit_for("壬", 1) == "玄武"
    assert tb.spirit_for("癸", 6) == "白虎"  # 癸起玄武：玄武/青龙/朱雀/勾陈/螣蛇/白虎


# ================================================================ 干支历法


def test_day_ganzhi_known_dates():
    """已知历史日期锚点：1900-01-01 甲戌 / 1949-10-01 甲子 / 2000-01-01 戊午。"""
    assert gz.day_ganzhi(date(1900, 1, 1)) == "甲戌"
    assert gz.day_ganzhi(date(1949, 10, 1)) == "甲子"
    assert gz.day_ganzhi(date(2000, 1, 1)) == "戊午"


def test_xun_void_rules():
    """旬空推导（旬空章：甲子旬中戌亥空）：抽查四旬。"""
    assert gz.xun_void_from_day("甲子") == ("戌", "亥")
    assert gz.xun_void_from_day("癸亥") == ("子", "丑")  # 甲寅旬（59-59%10=50 起）
    assert gz.xun_void_from_day("戊午") == ("子", "丑")  # 同甲寅旬
    assert gz.xun_void_from_day("戊子") == ("午", "未")  # 甲申旬
    assert gz.xun_void_from_day("丙午") == ("寅", "卯")  # 甲辰旬


def test_month_branch_boundaries():
    assert gz.month_branch(date(2026, 12, 26)) == "子"  # 大雪 12/7 后
    assert gz.month_branch(date(2026, 1, 5)) == "子"  # 1/6 前（上年子月）
    assert gz.month_branch(date(2026, 1, 10)) == "丑"
    assert gz.month_branch(date(2026, 2, 10)) == "寅"  # 立春 2/4 后


# ================================================================ 农历转换


def test_lunar_golden_dates():
    """春节与闰月黄金锚点（万年历公认事实）。"""
    assert lu.lunar_to_solar(2024, 1, 1) == date(2024, 2, 10)
    assert lu.lunar_to_solar(2025, 1, 1) == date(2025, 1, 29)
    assert lu.lunar_to_solar(2026, 1, 1) == date(2026, 2, 17)
    assert lu.lunar_to_solar(2020, 4, 1, is_leap=True) == date(2020, 5, 23)
    assert lu.solar_to_lunar(date(2020, 5, 23)) == (2020, 4, 1, True)
    assert lu.lunar_to_solar(2023, 2, 1, is_leap=True) == date(2023, 3, 22)


def test_lunar_roundtrip_year():
    """全年往返：2025 与 2023（含闰二月）每天 solar→lunar→solar 恒等。"""
    from datetime import timedelta

    for year in (2023, 2025):
        d = date(year, 1, 1)
        while d.year == year:
            y, m, dd, is_leap = lu.solar_to_lunar(d)
            assert lu.lunar_to_solar(y, m, dd, is_leap=is_leap) == d, d
            d += timedelta(days=1)


def test_lunar_invalid_inputs():
    with pytest.raises(ValueError):
        lu.lunar_to_solar(2025, 4, 1, is_leap=True)  # 2025 无闰四月
    with pytest.raises(ValueError):
        lu.lunar_to_solar(2024, 1, 31)  # 正月无三十一
    with pytest.raises(ValueError):
        lu.lunar_to_solar(1800, 1, 1)  # 超出历表


# ================================================================ 黄金卦例（语料即规范）


def _lines(chart: HexagramChart) -> dict[int, object]:
    return {ln.position: ln for ln in chart.lines}


def test_golden_g1_gen_weishan():
    """G1 艮为山（语料：未月癸亥日占流年得艮卦）——逐爻复现原书。"""
    chart = install_from_gua_name("艮为山", day_ganzhi="癸亥", month="未月")
    assert chart.ben_gua == "艮为山"
    assert chart.bian_gua is None
    assert chart.palace == "艮宫" and chart.palace_element == "土"
    L = _lines(chart)
    # 原书盘面（自下而上）：兄弟辰土/父母午火/子孙申金应/兄弟戌土/妻财子水/官鬼寅木世
    assert [(L[p].relative, L[p].branch, L[p].element) for p in range(1, 7)] == [
        ("兄弟", "辰", "土"), ("父母", "午", "火"), ("子孙", "申", "金"),
        ("兄弟", "戌", "土"), ("妻财", "子", "水"), ("官鬼", "寅", "木"),
    ]
    assert L[6].is_shi and L[3].is_ying  # 八纯卦世六应三
    assert chart.xun_void == ("子", "丑")  # 癸亥日甲寅旬子丑空
    assert L[1].spirit == "玄武" and L[6].spirit == "白虎"  # 癸日起玄武


def test_golden_g3_ze_huo_ge():
    """G3 泽火革（语料：酉月戊午日占求财得革卦）——坎宫四世，世4应1。"""
    chart = install_from_gua_name("泽火革", day_ganzhi="戊午", month="酉月")
    assert chart.palace == "坎宫" and chart.palace_element == "水"
    L = _lines(chart)
    assert [(L[p].relative, L[p].branch) for p in range(1, 7)] == [
        ("子孙", "卯"), ("官鬼", "丑"), ("兄弟", "亥"), ("兄弟", "亥"), ("父母", "酉"), ("官鬼", "未"),
    ]
    assert L[4].is_shi and L[1].is_ying
    assert L[1].spirit == "勾陈"  # 戊日起勾陈（标准；语料个别卦例勾陈螣蛇转录对调见 P-010）


def test_golden_g4_qian_zhi_xiaochu():
    """G4 乾之小畜（语料：戌月丙午日占得乾之小畜）——四爻阳动变巽。

    原书盘面：父母戌土′世/兄弟申金′/官鬼午火′动/父母辰土′应/妻财寅木′/子孙子水′
    变卦四爻：父母未土（按本宫乾金论六亲——语料实证口径）。
    """
    chart = install_from_gua_name("乾为天", day_ganzhi="丙午", month="戌月", moving_positions=(4,))
    assert chart.bian_gua == "风天小畜"
    L = _lines(chart)
    assert L[6].is_shi and L[3].is_ying
    assert L[4].coin is Coin.ZHONG and L[4].relative == "官鬼" and L[4].branch == "午"
    # 变爻：小畜外卦巽纳甲 未巳卯 → 四爻未土；六亲按本宫乾金 → 父母（语料：动 父母未土）
    assert L[4].bian_relative == "父母" and L[4].bian_branch == "未" and L[4].bian_element == "土"
    assert chart.xun_void == ("寅", "卯")  # 丙午日甲辰旬


def test_golden_g5_bo_bian_guan():
    """G5 山地剥变风地观（语料：戊子日占生产，剥变观）——乾宫五世，二爻阴动。"""
    chart = install_from_gua_name("山地剥", day_ganzhi="戊子", month="申月", moving_positions=(5,))
    assert chart.palace == "乾宫" and chart.palace_element == "金"  # 剥是乾宫五世卦
    assert chart.bian_gua == "风地观"
    L = _lines(chart)
    assert [(L[p].relative, L[p].branch) for p in range(1, 7)] == [
        ("父母", "未"), ("官鬼", "巳"), ("妻财", "卯"), ("父母", "戌"), ("子孙", "子"), ("妻财", "寅"),
    ]
    assert L[5].is_shi and L[2].is_ying  # 五世卦世五应二
    # 动爻：五爻子水交 → 变巳火；六亲按本宫乾金 → 官鬼（语料：子孙子水″世 动 官鬼巳火′）
    assert L[5].coin is Coin.JIAO
    assert L[5].bian_relative == "官鬼" and L[5].bian_branch == "巳"
    assert chart.xun_void == ("午", "未")  # 戊子日甲申旬
    # 六神按标准（戊日勾陈起初爻）——语料该卦例勾陈/螣蛇转录对调，见 P-010
    assert L[1].spirit == "勾陈" and L[2].spirit == "螣蛇"


# ================================================================ 起卦器


def test_parse_manual_all_aliases():
    assert parse_manual(["单", "少阳", "一背", "′", "1背", "单"]) == [Coin.SHAN] * 6
    assert parse_manual(["拆", "少阴", "二背", "″", "2背", "拆"]) == [Coin.CHAI] * 6
    assert parse_manual(["重", "老阳", "三背", "O", "3背", "重"]) == [Coin.ZHONG] * 6
    assert parse_manual(["交", "老阴", "三字", "X", "0背", "交"]) == [Coin.JIAO] * 6


def test_parse_manual_rejects_bad():
    with pytest.raises(ValueError):
        parse_manual(["单", "拆", "重", "交", "单"])  # 5 个
    with pytest.raises(ValueError):
        parse_manual(["单", "啥", "重", "交", "单", "拆"])  # 未识别 token


def test_cast_coins_seeded_reproducible():
    """注入 rng 可复现（纯函数属性：同种子同结果）。"""
    c1 = cast_coins(random.Random(42))
    c2 = cast_coins(random.Random(42))
    assert c1 == c2 and len(c1) == 6
    assert all(isinstance(c, Coin) for c in c1)


def test_throw_once_distribution():
    """三枚硬币背面数 0~3 均可能（粗验证不漏分支）。"""
    rng = random.Random(7)
    seen = {throw_once(rng) for _ in range(200)}
    assert seen == {Coin.SHAN, Coin.CHAI, Coin.ZHONG, Coin.JIAO}


def test_install_validates_input():
    with pytest.raises(ValueError):
        install([Coin.SHAN] * 5)  # 六掷少一
    with pytest.raises(ValueError):
        install_from_gua_name("不存在的卦")


def test_install_without_time_no_spirit_no_void():
    chart = install_from_gua_name("乾为天")
    assert chart.day_ganzhi is None and chart.xun_void is None
    assert all(ln.spirit is None for ln in chart.lines)


# ================================================================ 盘面展示


def test_book_layout_and_summary():
    chart = install_from_gua_name("艮为山", day_ganzhi="癸亥", month="未月")
    s = chart.summary()
    assert "艮为山" in s and "艮宫" in s and "未" in s and "癸亥" in s
    layout = chart.book_layout()
    assert len(layout) == 6
    assert any("世" in x for x in layout) and any("玄武" in x for x in layout)
    # 上爻在最上（官鬼寅木′世）
    assert "官鬼寅木" in layout[0]


# ================================================================ 伏神装卦
# 飞伏神章第二十八（设计存档 docs/模块设计/21-伏神装卦.md）。
# 全量扫描已实证：64 卦中"缺亲在首卦两见"不存在、"首卦六亲俱全"恒成立。


def test_fushen_golden_gou_book_example():
    """原书直接给定的验证例（L1047/L1061）：
    占得天风姤——"此卦寅木妻财在二爻，即以此寅木伏于姤卦亥水之下，
    姤卦二爻之亥水即为飞神，寅木妻财即为伏神"。"""
    chart = install_from_gua_name("天风姤")
    fu_lines = [ln for ln in chart.lines if ln.fu_relative]
    assert len(fu_lines) == 1  # 姤仅缺妻财
    ln = chart.lines[1]  # 二爻
    assert ln.relative == "子孙" and ln.ganzhi == "辛亥"  # 飞神：亥水
    assert ln.fu_relative == "妻财" and ln.fu_ganzhi == "甲寅"  # 伏神：寅木
    assert ln.fu_branch == "寅" and ln.fu_element == "木"


def test_fushen_weiji_missing_guangui():
    """火水未济（离宫三世）缺官鬼——用户实测卦 #12：
    首卦离为火三爻己亥水官鬼，伏于未济三爻戊午火之下。"""
    chart = install_from_gua_name("火水未济")
    fu_lines = [ln for ln in chart.lines if ln.fu_relative]
    assert len(fu_lines) == 1
    ln = chart.lines[2]  # 三爻
    assert ln.relative == "兄弟" and ln.ganzhi == "戊午"  # 飞神：午火
    assert ln.fu_relative == "官鬼" and ln.fu_ganzhi == "己亥"
    assert ln.fu_element == "水"


def test_fushen_pure_hexagram_none():
    """八纯卦六亲俱全 → 无伏神（负例）。"""
    for name in tb.PALACE_HEXAGRAM_NAMES.values():
        chart = install_from_gua_name(next(iter(name)))  # 各宫首卦即八纯
        assert all(ln.fu_relative is None for ln in chart.lines)


def test_fushen_bo_missing_xiongdi():
    """山地剥（乾宫五世）缺兄弟——首卦兄弟壬申金仅五爻一见，
    伏于剥五爻丙子水之下（全量扫描实证"缺亲在首卦两见"不存在）。"""
    chart = install_from_gua_name("山地剥")
    fu_lines = [ln for ln in chart.lines if ln.fu_relative]
    assert len(fu_lines) == 1
    ln = chart.lines[4]  # 五爻
    assert ln.relative == "子孙" and ln.ganzhi == "丙子"
    assert ln.fu_relative == "兄弟" and ln.fu_ganzhi == "壬申"


def test_fushen_all64_missing_always_found_in_chief():
    """全量不变量：64 卦每一缺亲必在宫首卦同爻位找到
    （原书"本宫首卦，父子财官六亲俱全"的实证；fail-fast 断言兜底）。"""
    REL = {"父母", "兄弟", "子孙", "妻财", "官鬼"}
    n_with_fu = 0
    for names in tb.PALACE_HEXAGRAM_NAMES.values():
        for name in names:
            chart = install_from_gua_name(name)  # 内部断言缺亲必补全
            missing = REL - {ln.relative for ln in chart.lines}
            attached = {ln.fu_relative for ln in chart.lines if ln.fu_relative}
            assert missing == attached, f"{name} 伏神装卦不全"
            if missing:
                n_with_fu += 1
    assert n_with_fu == 44  # 20 卦六亲俱全（8 纯卦 + 12）


def test_book_layout_shows_fushen():
    """book_layout 行尾缀"伏X"（记忆锚定/人眼比对用）。"""
    chart = install_from_gua_name("天风姤")
    layout = chart.book_layout()
    er = next(x for x in layout if x.startswith("二爻"))
    assert "伏妻财甲寅" in er
