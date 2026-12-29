"""六爻静态表：八宫64卦 / 纳甲 / 地支五行 / 六神起法。

设计文档 §2 的核心：**表与逻辑分离**——知识进表可审计（对照原书
八宫章/浑天甲子章/六亲歌章/世应章/六神章），逻辑薄可测试。

八宫64卦序不手抄 64 条 pattern——由京房变卦规则推导（一世~五世逐爻变、
游魂四爻回、归魂内卦回），再与 canonical 卦名表互相验证：非八纯卦名的前
两字 = 外卦象+内卦象（"泽山咸"→兑上艮下），名称与推导 pattern 互相咬合，
**表数据自带一致性校验**（import 时 fail-fast，写错立刻炸）。

语料转录偏差的处理原则（P-010，已核实）：浑天甲子章有形近 OCR 错
（"高在内"应为"离在内"、"辰在内"应为"艮在内"），个别卦例的六神
勾陈/螣蛇被对调——本表按标准规则书写，正确性由原书卦例（黄金测试集）
与原书自身的规则表（六神章表格）反验背书，不照抄语料错字。
"""
from core.divination.liuyao.models import POS_NAMES  # noqa: F401  （便于调用方统一引用）

# ---------------------------------------------------------------- 八经卦

# pattern: (初,二,三) 自下而上；True=阳。
TRIGRAMS: dict[str, tuple[str, tuple[bool, bool, bool]]] = {
    "乾": ("天", (True, True, True)),
    "兑": ("泽", (True, True, False)),
    "离": ("火", (True, False, True)),
    "震": ("雷", (True, False, False)),
    "巽": ("风", (False, True, True)),
    "坎": ("水", (False, True, False)),
    "艮": ("山", (False, False, True)),
    "坤": ("地", (False, False, False)),
}
SYMBOL_TO_TRIGRAM = {sym: name for name, (sym, _) in TRIGRAMS.items()}

# ---------------------------------------------------------------- 纳甲（京房）

# inner/outer 各三条，自下而上（初爻起）。对照原书浑天甲子章
# （"乾在内：子水、寅木、辰土，乾在外：午火、申金、戌土"……全表一致）。
NAJIA: dict[str, dict[str, list[tuple[str, str]]]] = {
    "乾": {"inner": [("甲", "子"), ("甲", "寅"), ("甲", "辰")], "outer": [("壬", "午"), ("壬", "申"), ("壬", "戌")]},
    "坎": {"inner": [("戊", "寅"), ("戊", "辰"), ("戊", "午")], "outer": [("戊", "申"), ("戊", "戌"), ("戊", "子")]},
    "艮": {"inner": [("丙", "辰"), ("丙", "午"), ("丙", "申")], "outer": [("丙", "戌"), ("丙", "子"), ("丙", "寅")]},
    "震": {"inner": [("庚", "子"), ("庚", "寅"), ("庚", "辰")], "outer": [("庚", "午"), ("庚", "申"), ("庚", "戌")]},
    "巽": {"inner": [("辛", "丑"), ("辛", "亥"), ("辛", "酉")], "outer": [("辛", "未"), ("辛", "巳"), ("辛", "卯")]},
    "离": {"inner": [("己", "卯"), ("己", "丑"), ("己", "亥")], "outer": [("己", "酉"), ("己", "未"), ("己", "巳")]},
    "坤": {"inner": [("乙", "未"), ("乙", "巳"), ("乙", "卯")], "outer": [("癸", "丑"), ("癸", "亥"), ("癸", "酉")]},
    "兑": {"inner": [("丁", "巳"), ("丁", "卯"), ("丁", "丑")], "outer": [("丁", "亥"), ("丁", "酉"), ("丁", "未")]},
}

# ---------------------------------------------------------------- 八宫

# 宫序（乾坎艮震巽离坤兑）与宫五行——原书六亲歌章口径
PALACE_ELEMENTS: dict[str, str] = {
    "乾": "金", "坎": "水", "艮": "土", "震": "木",
    "巽": "木", "离": "火", "坤": "土", "兑": "金",
}

# canonical 八宫卦序（本宫/一世~五世/游魂/归魂）——与语料八宫章一致
# （语料兑宫卦序实测无误：泽山咸/水山蹇均在正确位置，见 P-010 核实记录）
PALACE_HEXAGRAM_NAMES: dict[str, list[str]] = {
    "乾": ["乾为天", "天风姤", "天山遁", "天地否", "风地观", "山地剥", "火地晋", "火天大有"],
    "坎": ["坎为水", "水泽节", "水雷屯", "水火既济", "泽火革", "雷火丰", "地火明夷", "地水师"],
    "艮": ["艮为山", "山火贲", "山天大畜", "山泽损", "火泽睽", "天泽履", "风泽中孚", "风山渐"],
    "震": ["震为雷", "雷地豫", "雷水解", "雷风恒", "地风升", "水风井", "泽风大过", "泽雷随"],
    "巽": ["巽为风", "风天小畜", "风火家人", "风雷益", "天雷无妄", "火雷噬嗑", "山雷颐", "山风蛊"],
    "离": ["离为火", "火山旅", "火风鼎", "火水未济", "山水蒙", "风水涣", "天水讼", "天火同人"],
    "坤": ["坤为地", "地雷复", "地泽临", "地天泰", "雷天大壮", "泽天夬", "水天需", "水地比"],
    "兑": ["兑为泽", "泽水困", "泽地萃", "泽山咸", "水山蹇", "地山谦", "雷山小过", "雷泽归妹"],
}

# 京房变卦规则的变爻集合（1~6 编号）：本宫无变；游魂=五世基础四爻回；
# 归魂=游魂基础内卦回（即只剩五爻变）。与世位一一对应。
_CHANGE_SETS: tuple[tuple[int, ...], ...] = (
    (), (1,), (1, 2), (1, 2, 3), (1, 2, 3, 4), (1, 2, 3, 4, 5), (1, 2, 3, 5), (5,),
)
_SHI_POS: tuple[int, ...] = (6, 1, 2, 3, 4, 5, 4, 3)  # 本宫~归魂的世位；应=世隔两位


def _flip(pattern: tuple[bool, ...], lines_to_flip: tuple[int, ...]) -> tuple[bool, ...]:
    return tuple(not v if (i + 1) in lines_to_flip else v for i, v in enumerate(pattern))


def _decompose(name: str, pattern: tuple[bool, ...]) -> None:
    """名称自检：非八纯卦名前两字=外象+内象，且与 pattern 咬合（fail-fast）。"""
    if "为" in name and len(name) == 3:  # 八纯："乾为天"
        tri = name[0]
        assert TRIGRAMS[tri][1] == pattern[:3] == pattern[3:], f"八纯卦 {name} 与 pattern 不符"
        assert TRIGRAMS[tri][0] == name[2], f"八纯卦 {name} 象不符"
        return
    outer = SYMBOL_TO_TRIGRAM[name[0]]
    inner = SYMBOL_TO_TRIGRAM[name[1]]
    assert TRIGRAMS[outer][1] == pattern[3:], f"{name} 外卦 {outer} 与 pattern 不符"
    assert TRIGRAMS[inner][1] == pattern[:3], f"{name} 内卦 {inner} 与 pattern 不符"


def _build_index() -> tuple[dict, dict]:
    by_pattern: dict[tuple[bool, ...], dict] = {}
    by_name: dict[str, dict] = {}
    for palace, names in PALACE_HEXAGRAM_NAMES.items():
        pure = TRIGRAMS[palace][1]
        for seq_idx, changes in enumerate(_CHANGE_SETS):
            pattern = _flip(pure + pure, changes)
            name = names[seq_idx]
            _decompose(name, pattern)
            info = {
                "name": name,
                "palace": palace,
                "palace_element": PALACE_ELEMENTS[palace],
                "seq_idx": seq_idx,
                "seq_name": ("本宫", "一世", "二世", "三世", "四世", "五世", "游魂", "归魂")[seq_idx],
                "shi_pos": _SHI_POS[seq_idx],
                "pattern": pattern,
                "inner_tri": None,  # 下方由 pattern 反查填充
                "outer_tri": None,
            }
            # 内外卦名由 pattern 反查（名称自检已保证一致）
            info["inner_tri"] = next(n for n, (_, p) in TRIGRAMS.items() if p == pattern[:3])
            info["outer_tri"] = next(n for n, (_, p) in TRIGRAMS.items() if p == pattern[3:])
            if pattern in by_pattern:
                raise ValueError(f"pattern 冲突: {name}")
            by_pattern[pattern] = info
            by_name[name] = info
    if len(by_name) != 64:
        raise ValueError(f"64 卦不齐: {len(by_name)}")
    return by_pattern, by_name


HEX_BY_PATTERN, HEX_BY_NAME = _build_index()


def find_hexagram(pattern: tuple[bool, ...]) -> dict:
    """六爻阴阳 pattern（初爻在前）→ 卦信息 dict。"""
    try:
        return HEX_BY_PATTERN[pattern]
    except KeyError:
        raise ValueError(f"未知的六爻组合: {pattern}") from None


def hexagram_by_name(name: str) -> dict:
    try:
        return HEX_BY_NAME[name]
    except KeyError:
        raise ValueError(f"未知卦名: {name}") from None


def najia_at(hexa: dict, position: int) -> tuple[str, str]:
    """某卦第 position 爻（1~6）的纳甲干支 → (干, 支)。"""
    if not 1 <= position <= 6:
        raise ValueError(f"爻位 {position} 越界")
    side = "inner" if position <= 3 else "outer"
    entry = NAJIA[hexa[f"{side}_tri"]][side]
    return entry[position - 1] if position <= 3 else entry[position - 4]


# ---------------------------------------------------------------- 五行六亲

BRANCH_ELEMENT: dict[str, str] = {
    "子": "水", "丑": "土", "寅": "木", "卯": "木", "辰": "土", "巳": "火",
    "午": "火", "未": "土", "申": "金", "酉": "金", "戌": "土", "亥": "水",
}
_WUXING_SHENG = {"金": "水", "水": "木", "木": "火", "火": "土", "土": "金"}
_WUXING_KE = {"金": "木", "木": "土", "土": "水", "水": "火", "火": "金"}


def liuqin(palace_element: str, line_element: str) -> str:
    """宫五行为'我'，爻五行论六亲（六亲歌章规则）。

    同我=兄弟 生我=父母 我生=子孙 克我=官鬼 我克=妻财
    """
    if line_element == palace_element:
        return "兄弟"
    if _WUXING_SHENG[line_element] == palace_element:
        return "父母"
    if _WUXING_SHENG[palace_element] == line_element:
        return "子孙"
    if _WUXING_KE[line_element] == palace_element:
        return "官鬼"
    return "妻财"  # _WUXING_KE[palace_element] == line_element


# ---------------------------------------------------------------- 六神

# 标准六神序（原书六神章表按"每日一行"排列，与标准规则一致；
# 该章个别卦例图表的勾陈/螣蛇为转录对调，见 P-010，实现按标准）
SIX_SPIRITS: tuple[str, ...] = ("青龙", "朱雀", "勾陈", "螣蛇", "白虎", "玄武")
_STEM_START: dict[str, int] = {
    "甲": 0, "乙": 0, "丙": 1, "丁": 1, "戊": 2,
    "己": 3, "庚": 4, "辛": 4, "壬": 5, "癸": 5,
}


def spirit_for(day_stem: str, position: int) -> str:
    """日干定初爻起始六神，自下而上轮排。甲乙青龙…戊勾陈己螣蛇庚辛白虎壬癸玄武。"""
    return SIX_SPIRITS[(_STEM_START[day_stem] + position - 1) % 6]
