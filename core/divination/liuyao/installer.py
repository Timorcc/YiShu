"""装卦核心：六掷 + 起卦时间 → 完整卦盘（阶段2 · 模块1）。

纯函数：全部知识查表（tables.py），逻辑只有组装（架构分层原则 1：
领域算法与智能体解耦——阶段 3 的 Agent 只调用本函数，不参与排盘计算）。

装卦五步（对应 docs/模块设计/10-六爻排盘.md 数据流）：
1. 六掷 pattern（初爻在前）→ 查八宫表 → 本卦名/宫/世位；
2. 动爻翻转 → 变卦 pattern → 变卦名；
3. 纳甲（内外卦查表）→ 干支 → 地支五行 → 六亲（按本卦宫五行）；
4. 变卦爻的六亲仍按**本宫**论（原书口径：乾之小畜变卦上爻卯木标"妻财"，
   即按乾宫金断——语料卦例 G4 实证）；
5. 世应（世隔两位=应）、六神（日干起）、旬空（日柱起）；
6. 伏神（飞伏神章第二十八）：本卦缺亲从宫首卦同爻位借。

注意：世应只标注本卦（增删卜易断法以本卦世应用神为准；变卦自身的世应
仅原书排版展示用，不入数据契约）。
"""

from core.divination.liuyao import ganzhi as gz
from core.divination.liuyao import tables as tb
from core.divination.liuyao.models import Coin, HexagramChart, YaoLine


def install(
    coins: list[Coin],
    *,
    day_ganzhi: str | None = None,
    month: str | None = None,
) -> HexagramChart:
    """六掷（初爻在前）+ 可选时间信息 → 完整卦盘。

    day_ganzhi：如 "癸亥"——给则装六神/旬空；不给则两者留空（复盘静盘）。
    month：月建如 "未" 或 "未月"（自动剥"月"字）。
    """
    if len(coins) != 6:
        raise ValueError(f"需要六掷（初爻~上爻），得到 {len(coins)} 个")
    pattern = tuple(c.is_yang for c in coins)
    hexa = tb.find_hexagram(pattern)

    moving = [i for i, c in enumerate(coins) if c.is_moving]  # 0-based
    bian_hexa = None
    if moving:
        bian_pattern = tuple(not v if i in moving else v for i, v in enumerate(pattern))
        bian_hexa = tb.find_hexagram(bian_pattern)

    shi = hexa["shi_pos"]
    ying = shi + 3 if shi <= 3 else shi - 3  # 隔两位
    day_stem = day_ganzhi[0] if day_ganzhi else None

    lines: list[YaoLine] = []
    for pos in range(1, 7):
        stem, branch = tb.najia_at(hexa, pos)
        element = tb.BRANCH_ELEMENT[branch]
        line = YaoLine(
            position=pos,
            coin=coins[pos - 1],
            ganzhi=stem + branch,
            branch=branch,
            element=element,
            relative=tb.liuqin(hexa["palace_element"], element),
            spirit=tb.spirit_for(day_stem, pos) if day_stem else None,
            is_shi=(pos == shi),
            is_ying=(pos == ying),
        )
        if coins[pos - 1].is_moving and bian_hexa is not None:
            b_stem, b_branch = tb.najia_at(bian_hexa, pos)
            line.bian_ganzhi = b_stem + b_branch
            line.bian_branch = b_branch
            line.bian_element = tb.BRANCH_ELEMENT[b_branch]
            # 变爻六亲按本宫论（原书口径，见模块 docstring）
            line.bian_relative = tb.liuqin(hexa["palace_element"], line.bian_element)
        lines.append(line)

    _attach_fushen(hexa, lines)

    month_clean = month.rstrip("月") if month else None
    return HexagramChart(
        ben_gua=hexa["name"],
        bian_gua=bian_hexa["name"] if bian_hexa else None,
        palace=f"{hexa['palace']}宫",
        palace_element=hexa["palace_element"],
        lines=lines,
        day_ganzhi=day_ganzhi,
        month=month_clean,
        xun_void=gz.xun_void_from_day(day_ganzhi) if day_ganzhi else None,
    )


# 六亲全集（伏神缺亲判定）：本卦缺哪些亲，就去宫首卦同爻位借哪些
_FIVE_RELATIVES = frozenset({"父母", "兄弟", "子孙", "妻财", "官鬼"})


def _attach_fushen(hexa: dict, lines: list[YaoLine]) -> None:
    """伏神装卦（飞伏神章第二十八，设计存档 docs/模块设计/21）。

    原书口径："若用神不现……于宫首卦寻之，因本宫首卦，父子财官六亲
    俱全之故耳"（语料 L1047）。**同位相伏**：首卦某爻之亲伏于本卦同
    爻位之下（天风姤例：首卦二爻寅木妻财伏姤二爻亥水之下，L1061）。
    首卦该亲两见时**两处都标**（山地剥缺兄弟，乾为天四/五爻皆申金——
    装卦给全事实）；断卦时取用哪个伏神是推理层（LLM 九步链）的裁量。
    """
    present = {ln.relative for ln in lines}
    missing = _FIVE_RELATIVES - present
    if not missing:
        return  # 六亲俱全（八纯卦等）无伏神
    chief = tb.hexagram_by_name(tb.PALACE_HEXAGRAM_NAMES[hexa["palace"]][0])
    for pos, ln in enumerate(lines, start=1):
        stem, branch = tb.najia_at(chief, pos)
        element = tb.BRANCH_ELEMENT[branch]
        relative = tb.liuqin(hexa["palace_element"], element)
        if relative not in missing:
            continue
        ln.fu_ganzhi = stem + branch
        ln.fu_branch = branch
        ln.fu_element = element
        ln.fu_relative = relative
    # 首卦六亲俱全（原书明证）→ 缺亲必全部找到；fail-fast 兜底
    attached = {ln.fu_relative for ln in lines if ln.fu_relative}
    assert missing <= attached, f"宫首卦未补全缺亲: {missing - attached}"


def install_from_gua_name(
    gua_name: str,
    *,
    day_ganzhi: str | None = None,
    month: str | None = None,
    moving_positions: tuple[int, ...] = (),
) -> HexagramChart:
    """卦名直达 + 指定动爻 → 卦盘（复盘/黄金测试用，非起卦入口）。

    动爻按"阳动(重)/阴动(交)"自洽决定：原爻阳→重，原爻阴→交。
    """
    hexa = tb.hexagram_by_name(gua_name)
    coins: list[Coin] = []
    for pos in range(1, 7):
        is_yang = hexa["pattern"][pos - 1]
        if pos in moving_positions:
            coins.append(Coin.ZHONG if is_yang else Coin.JIAO)
        else:
            coins.append(Coin.SHAN if is_yang else Coin.CHAI)
    return install(coins, day_ganzhi=day_ganzhi, month=month)
