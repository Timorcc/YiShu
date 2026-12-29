"""农历 ↔ 公历转换：内嵌 1900-2100 标准历表（纯数据模块，无外部依赖）。

为什么是查表不是公式：农历以天文新月定朔、以无中气之月置闰——新月时刻
是观测数据，无法算术推导，全世界的日历实现（万年历 App/寿星历）本质都是
历表驱动。本表取自广泛使用的公开历表（jjonline/calendar.js 经典数据，
1900-2100），用已知历史日期做黄金校验（tests/test_liuyao_time.py）：
2024-02-10 / 2025-01-29 / 2026-02-17 均为春节正月初一；2020-05-23 闰四月初一。

每项数据编码（bit 布局，与源表一致）：
- bit 4~15：十二个月的大小（1=30天 0=29天），bit(16-m) = 第 m 月
- bit 0~3：闰月月份数（0=无闰月）
- bit 16：闰月是否大月（30 天）

六爻起卦时间链：用户输入公历或农历 → 本模块统一为公历日期 →
ganzhi.py 算日干支/月建/旬空。农历年份干支仅用于展示（(年-4)%10/%12）。
"""
from datetime import date, timedelta

# 1900-2100 年农历历表（bit 布局见模块 docstring）
_LUNAR_DATA: list[int] = [
    0x04bd8, 0x04ae0, 0x0a570, 0x054d5, 0x0d260, 0x0d950, 0x16554, 0x056a0, 0x09ad0, 0x055d2,  # 1900-1909
    0x04ae0, 0x0a5b6, 0x0a4d0, 0x0d250, 0x1d255, 0x0b540, 0x0d6a0, 0x0ada2, 0x095b0, 0x14977,  # 1910-1919
    0x04970, 0x0a4b0, 0x0b4b5, 0x06a50, 0x06d40, 0x1ab54, 0x02b60, 0x09570, 0x052f2, 0x04970,  # 1920-1929
    0x06566, 0x0d4a0, 0x0ea50, 0x16a95, 0x05ad0, 0x02b60, 0x186e3, 0x092e0, 0x1c8d7, 0x0c950,  # 1930-1939
    0x0d4a0, 0x1d8a6, 0x0b550, 0x056a0, 0x1a5b4, 0x025d0, 0x092d0, 0x0d2b2, 0x0a950, 0x0b557,  # 1940-1949
    0x06ca0, 0x0b550, 0x15355, 0x04da0, 0x0a5b0, 0x14573, 0x052b0, 0x0a9a8, 0x0e950, 0x06aa0,  # 1950-1959
    0x0aea6, 0x0ab50, 0x04b60, 0x0aae4, 0x0a570, 0x05260, 0x0f263, 0x0d950, 0x05b57, 0x056a0,  # 1960-1969
    0x096d0, 0x04dd5, 0x04ad0, 0x0a4d0, 0x0d4d4, 0x0d250, 0x0d558, 0x0b540, 0x0b6a0, 0x195a6,  # 1970-1979
    0x095b0, 0x049b0, 0x0a974, 0x0a4b0, 0x0b27a, 0x06a50, 0x06d40, 0x0af46, 0x0ab60, 0x09570,  # 1980-1989
    0x04af5, 0x04970, 0x064b0, 0x074a3, 0x0ea50, 0x06b58, 0x05ac0, 0x0ab60, 0x096d5, 0x092e0,  # 1990-1999
    0x0c960, 0x0d954, 0x0d4a0, 0x0da50, 0x07552, 0x056a0, 0x0abb7, 0x025d0, 0x092d0, 0x0cab5,  # 2000-2009
    0x0a950, 0x0b4a0, 0x0baa4, 0x0ad50, 0x055d9, 0x04ba0, 0x0a5b0, 0x15176, 0x052b0, 0x0a930,  # 2010-2019
    0x07954, 0x06aa0, 0x0ad50, 0x05b52, 0x04b60, 0x0a6e6, 0x0a4e0, 0x0d260, 0x0ea65, 0x0d530,  # 2020-2029
    0x05aa0, 0x076a3, 0x096d0, 0x04afb, 0x04ad0, 0x0a4d0, 0x1d0b6, 0x0d250, 0x0d520, 0x0dd45,  # 2030-2039
    0x0b5a0, 0x056d0, 0x055b2, 0x049b0, 0x0a577, 0x0a4b0, 0x0aa50, 0x1b255, 0x06d20, 0x0ada0,  # 2040-2049
    0x14b63, 0x09370, 0x049f8, 0x04970, 0x064b0, 0x168a6, 0x0ea50, 0x06aa0, 0x1a6c4, 0x0aae0,  # 2050-2059
    0x092e0, 0x0d2e3, 0x0c960, 0x0d557, 0x0d4a0, 0x0da50, 0x05d55, 0x056a0, 0x0a6d0, 0x055d4,  # 2060-2069
    0x052d0, 0x0a9b8, 0x0a950, 0x0b4a0, 0x0b6a6, 0x0ad50, 0x055a0, 0x0aba4, 0x0a5b0, 0x052b0,  # 2070-2079
    0x0b273, 0x06930, 0x07337, 0x06aa0, 0x0ad50, 0x14b55, 0x04b60, 0x0a570, 0x054e4, 0x0d160,  # 2080-2089
    0x0e968, 0x0d520, 0x0daa0, 0x16aa6, 0x056d0, 0x04ae0, 0x0a9d4, 0x0a2d0, 0x0d150, 0x0f252,  # 2090-2099
    0x0d520,  # 2100-2100
]

_BASE = date(1900, 1, 31)  # 农历 1900 年正月初一对应的公历日


def _leap_month(year: int) -> int:
    return _LUNAR_DATA[year - 1900] & 0xF


def _leap_days(year: int) -> int:
    if not _leap_month(year):
        return 0
    return 30 if _LUNAR_DATA[year - 1900] & 0x10000 else 29


def _month_days(year: int, month: int) -> int:
    """第 month 月（1~12，不含闰月）的天数。"""
    return 30 if _LUNAR_DATA[year - 1900] & (0x10000 >> month) else 29


def _year_days(year: int) -> int:
    return 348 + bin(_LUNAR_DATA[year - 1900] & 0xFFF0).count("1") + _leap_days(year)


def lunar_to_solar(year: int, month: int, day: int, is_leap: bool = False) -> date:
    """农历年月日（闰月用 is_leap 标记）→ 公历日期。

    月序约定（历法事实，决定 offset 的分支）：
    - 闰月位于其本月**之后**（闰四月 = 四月过完再闰）；
    - 普通月 M 之前 = 第 1..M-1 月 + （闰月天数, 若闰月号 < M）；
    - 闰 M 月之前 = 第 1..M 月（含 M 本月——闰月跟在 M 月后头）。
    """
    if not 1900 <= year <= 2100:
        raise ValueError(f"农历年份 {year} 超出历表范围 1900-2100")
    if not 1 <= month <= 12:
        raise ValueError(f"非法农历月: {month}")
    leap = _leap_month(year)
    if is_leap:
        if leap == 0:
            raise ValueError(f"{year} 年无闰月")
        if month != leap:
            raise ValueError(f"{year} 年闰月为第 {leap} 月，不是第 {month} 月")
    max_day = _leap_days(year) if is_leap else _month_days(year, month)
    if not 1 <= day <= max_day:
        raise ValueError(f"{year} 年{'闰' if is_leap else ''}第 {month} 月没有第 {day} 天")
    offset = sum(_year_days(y) for y in range(1900, year))
    if is_leap:
        offset += sum(_month_days(year, m) for m in range(1, month + 1))
    else:
        offset += sum(_month_days(year, m) for m in range(1, month))
        if 0 < leap < month:
            offset += _leap_days(year)
    return _BASE + timedelta(days=offset + day - 1)


def solar_to_lunar(d: date) -> tuple[int, int, int, bool]:
    """公历 → (农历年, 月, 日, 是否闰月)。闰月的月号 = 其本月号（is_leap=True 区分）。"""
    if d < _BASE:
        raise ValueError("早于 1900-01-31（历表起点）")
    offset = (d - _BASE).days
    year = 1900
    while offset >= _year_days(year):
        offset -= _year_days(year)
        year += 1
    leap = _leap_month(year)
    month = 1
    is_leap = False
    while True:
        days = _month_days(year, month)
        if offset < days:
            break  # 落在本月
        offset -= days
        if month == leap:  # 本月之后是闰月，先检查是否落在其中
            if offset < _leap_days(year):
                is_leap = True  # 月号保持 leap，is_leap 标记
                break
            offset -= _leap_days(year)
        month += 1
    return year, month, offset + 1, is_leap


# ---------------------------------------------------------------- 展示辅助

_MONTH_CN = ("正", "二", "三", "四", "五", "六", "七", "八", "九", "十", "冬", "腊")
_DAY_CN = ("初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "初九", "初十",
           "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
           "廿一", "廿二", "廿三", "廿四", "廿五", "廿六", "廿七", "廿八", "廿九", "三十")


def lunar_date_cn(d: date) -> str:
    """公历日期 → 农历展示串，如「丙午年冬月初八」（展示用，断卦走干支）。"""
    y, m, dd, is_leap = solar_to_lunar(d)
    stem = "甲乙丙丁戊己庚辛壬癸"[(y - 4) % 10]
    branch = "子丑寅卯辰巳午未申酉戌亥"[(y - 4) % 12]
    zodiac = "鼠牛虎兔龙蛇马羊猴鸡狗猪"[(y - 4) % 12]
    return f"{stem}{branch}{zodiac}年{'闰' if is_leap else ''}{_MONTH_CN[m-1]}月{_DAY_CN[dd-1]}"
