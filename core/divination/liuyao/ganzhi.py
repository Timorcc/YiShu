"""干支历法工具：公历→日干支 / 旬空 / 月建（纯函数、无状态）。

日干支公式：idx = (JDN - 11) mod 60（0=甲子）。
锚点校验（tests/test_liuyao_ganzhi.py）：
- 1900-01-01 = 甲戌日（JDN 2415021 → idx 10）
- 1949-10-01 = 甲子日（历史广泛记载的对照点）
- 2000-01-01 = 戊午日

月建说明：六爻断卦以**节气**定月令（立春起寅月……大雪起子月），v1 用
固定近似边界（±1 日误差），实占可手动覆盖（CLI --month）。
"""
from datetime import date

STEMS = "甲乙丙丁戊己庚辛壬癸"
BRANCHES = "子丑寅卯辰巳午未申酉戌亥"

# 节气近似边界（月,日,月支）：小寒(1/6)丑 立春(2/4)寅 惊蛰(3/6)卯
# 清明(4/5)辰 立夏(5/6)巳 芒种(6/6)午 小暑(7/7)未 立秋(8/8)申
# 白露(9/8)酉 寒露(10/8)戌 立冬(11/7)亥 大雪(12/7)子
_SOLAR_BOUNDS: tuple[tuple[int, int, str], ...] = (
    (1, 6, "丑"), (2, 4, "寅"), (3, 6, "卯"), (4, 5, "辰"), (5, 6, "巳"),
    (6, 6, "午"), (7, 7, "未"), (8, 8, "申"), (9, 8, "酉"), (10, 8, "戌"),
    (11, 7, "亥"), (12, 7, "子"),
)


def jdn(d: date) -> int:
    """格里历 → 儒略日数（Fliegel & Van Flandern 公式，纯整数运算）。"""
    a = (14 - d.month) // 12
    y = d.year + 4800 - a
    m = d.month + 12 * a - 3
    return d.day + (153 * m + 2) // 5 + 365 * y + y // 4 - y // 100 + y // 400 - 32045


def ganzhi_name(idx: int) -> str:
    return STEMS[idx % 10] + BRANCHES[idx % 12]


def day_ganzhi(d: date) -> str:
    return ganzhi_name((jdn(d) - 11) % 60)


def ganzhi_index(name: str) -> int:
    """干支名（60 甲子内）→ 序号 0~59；非法名抛 ValueError。"""
    for i in range(60):
        if ganzhi_name(i) == name:
            return i
    raise ValueError(f"非法干支名: {name}")


def xun_void(day_index: int) -> tuple[str, str]:
    """旬空：日柱所在旬（10 日）中缺的两个地支。

    旬首 = day - day%10（必是甲X日）；旬内覆盖 10 个连续地支，
    60=10×6，每旬恰缺两支——"甲子旬中戌亥空"的通用推导。
    """
    start = day_index - day_index % 10
    covered = {(start + j) % 12 for j in range(10)}
    missing = [b for b in range(12) if b not in covered]
    return BRANCHES[missing[0]], BRANCHES[missing[1]]


def xun_void_from_day(day_name: str) -> tuple[str, str]:
    return xun_void(ganzhi_index(day_name))


def month_branch(d: date) -> str:
    """日期 → 月建地支（节气近似边界，误差 ±1 日；精确场景用 --month 覆盖）。

    取"不晚于该日期的最后一个节气边界"；1/6 前属于上一年的子月（大雪段）。
    """
    t = d.month * 100 + d.day
    current = "子"  # 12/7 ~ 1/5 的跨年子月段
    for bm, bd, br in _SOLAR_BOUNDS:
        if bm * 100 + bd <= t:
            current = br
    return current
