"""六爻盘面数据契约：字段名即阶段3 Agent prompt 的引用名（一次定稿避免返工）。

设计文档：docs/模块设计/10-六爻排盘.md。
"""
from enum import StrEnum

from pydantic import BaseModel

POS_NAMES = ("初爻", "二爻", "三爻", "四爻", "五爻", "上爻")


class Coin(StrEnum):
    """铜钱一掷的四态（占卦法章原文口径）。

    单=一背(少阳′) 拆=二背(少阴″) 重=三背(老阳O动) 交=三字即零背(老阴X动)。
    """

    SHAN = "单"
    CHAI = "拆"
    ZHONG = "重"
    JIAO = "交"

    @property
    def is_yang(self) -> bool:
        return self in (Coin.SHAN, Coin.ZHONG)

    @property
    def is_moving(self) -> bool:
        return self in (Coin.ZHONG, Coin.JIAO)


class YaoLine(BaseModel):
    """一爻的完整装卦信息。"""

    position: int  # 1~6，初爻~上爻（自下而上，与原书口径一致）
    coin: Coin
    ganzhi: str  # 本卦纳甲干支，如 "甲子"
    branch: str  # 地支
    element: str  # 爻五行（由支定）
    relative: str  # 六亲（按本卦宫五行）：兄弟/子孙/妻财/官鬼/父母
    spirit: str | None = None  # 六神（需日干）：青龙/朱雀/勾陈/螣蛇/白虎/玄武
    is_shi: bool = False  # 世
    is_ying: bool = False  # 应（隔世两位）
    # ---- 动爻才有：变出之爻。六亲仍按本宫论（原书口径：乾之小畜变卦
    # 上爻卯木标"妻财"即按乾宫金断，见 docs/模块设计/10 §实测）----
    bian_ganzhi: str | None = None
    bian_branch: str | None = None
    bian_element: str | None = None
    bian_relative: str | None = None
    # ---- 伏神（飞伏神章第二十八）：本卦缺某六亲时，从本宫首卦同爻位借。
    # 同位相伏（天风姤例：首卦二爻寅木妻财伏姤二爻亥水之下）。
    # 首卦该亲两见时两处都标（山地剥缺兄弟，乾为天四/五爻皆申金——
    # 装卦给全事实；判断取用哪个伏神由推理层裁量）----
    fu_ganzhi: str | None = None
    fu_branch: str | None = None
    fu_element: str | None = None
    fu_relative: str | None = None

    @property
    def mark(self) -> str:
        """原书爻符体系（清洗阶段白名单保护的那套）：′ ″ O X。"""
        if self.coin is Coin.ZHONG:
            return "O"
        if self.coin is Coin.JIAO:
            return "X"
        return "′" if self.coin.is_yang else "″"


class HexagramChart(BaseModel):
    """完整卦盘 = 阶段3 Agent 工具返回值。"""

    ben_gua: str  # 本卦名
    bian_gua: str | None = None  # 变卦名（有动爻才有）
    palace: str  # 属宫，如 "乾宫"
    palace_element: str  # 宫五行
    lines: list[YaoLine]  # 六爻，初爻在前
    day_ganzhi: str | None = None  # 日干支（六神/旬空依据）
    month: str | None = None  # 月建，如 "未月"
    xun_void: tuple[str, str] | None = None  # 旬空两支

    @property
    def shi_pos(self) -> int:
        return next(ln.position for ln in self.lines if ln.is_shi)

    def summary(self) -> str:
        parts = [f"【{self.ben_gua}】", f"{self.palace}({self.palace_element})", f"世{self.shi_pos}应{self.shi_pos - 3 if self.shi_pos > 3 else self.shi_pos + 3}"]
        if self.bian_gua:
            parts.append(f"变[{self.bian_gua}]")
        if self.month:
            parts.append(f"{self.month}月")
        if self.day_ganzhi:
            parts.append(f"{self.day_ganzhi}日")
        if self.xun_void:
            parts.append(f"旬空:{''.join(self.xun_void)}")
        return " ".join(parts)

    def book_layout(self) -> list[str]:
        """自上而下的原书同构排版（人眼可与原书卦例直接比对）。"""
        out: list[str] = []
        for ln in reversed(self.lines):
            base = f"{ln.relative}{ln.branch}{ln.element}{ln.mark}"
            if ln.is_shi:
                base += "世"
            elif ln.is_ying:
                base += "应"
            parts = [POS_NAMES[ln.position - 1]]
            if ln.spirit:
                parts.append(ln.spirit)
            parts.append(base)
            if ln.fu_relative:
                # 伏神：飞神行尾缀"伏X"（原书盘面里伏神以小字附于飞神旁）
                parts.append(f"伏{ln.fu_relative}{ln.fu_ganzhi}")
            if ln.bian_relative:
                parts.append(f"动→{ln.bian_relative}{ln.bian_branch}{ln.bian_element}")
            out.append(" ".join(parts))
        return out
