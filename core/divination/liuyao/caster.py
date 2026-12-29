"""起卦：手动逐爻输入 + 三铜钱随机掷（阶段2 · 模块1）。

两个入口（2026-12-26 用户定稿）：
- 手动输入排卦：用户在别处实摇后逐爻录入（初爻~上爻的 单/拆/重/交）；
- 在线摇卦：三枚虚拟铜钱随机掷六次（rng 可注入——测试可复现）。

背面数→爻（原书占卦法章原文口径）：
一背=单（少阳′）/ 二背=拆（少阴″）/ 三背=重（老阳O动）/ 三字（零背）=交（老阴X动）。
"""

import random

from core.divination.liuyao.models import Coin

# 手动输入别名表：canonical 单/拆/重/交 + 少阳少阴老阳老阴 + 背数写法 + 爻符
_ALIASES: dict[str, Coin] = {
    "单": Coin.SHAN, "少阳": Coin.SHAN, "一背": Coin.SHAN, "1背": Coin.SHAN, "′": Coin.SHAN,
    "拆": Coin.CHAI, "少阴": Coin.CHAI, "二背": Coin.CHAI, "2背": Coin.CHAI, "″": Coin.CHAI,
    "重": Coin.ZHONG, "老阳": Coin.ZHONG, "三背": Coin.ZHONG, "3背": Coin.ZHONG, "O": Coin.ZHONG,
    "交": Coin.JIAO, "老阴": Coin.JIAO, "三字": Coin.JIAO, "0背": Coin.JIAO, "X": Coin.JIAO,
}


def parse_manual(tokens: list[str]) -> list[Coin]:
    """手动逐爻输入 → 六掷。顺序：初爻~上爻（与原书报卦习惯一致）。

    接受别名：单/拆/重/交、少阳/少阴/老阳/老阴、一背/二背/三背/三字、′/″/O/X。
    """
    if len(tokens) != 6:
        raise ValueError(f"需要六爻（初爻~上爻），得到 {len(tokens)} 个：{tokens}")
    coins: list[Coin] = []
    for i, tok in enumerate(tokens, 1):
        key = tok.strip()
        if key not in _ALIASES:
            raise ValueError(f"第 {i} 爻无法识别: {tok!r}（可用：单/拆/重/交、少阳/少阴/老阳/老阴、一背/二背/三背/三字、′/″/O/X）")
        coins.append(_ALIASES[key])
    return coins


def throw_once(rng: random.Random) -> Coin:
    """掷三枚铜钱一次 → 单/拆/重/交。"""
    backs = sum(1 for _ in range(3) if rng.random() < 0.5)  # 每枚 背/字 等概率
    return {1: Coin.SHAN, 2: Coin.CHAI, 3: Coin.ZHONG, 0: Coin.JIAO}[backs]


def cast_coins(rng: random.Random | None = None) -> list[Coin]:
    """在线摇卦：六掷，初爻在前。rng 注入以便测试复现；缺省用系统熵。"""
    rng = rng or random.Random()
    return [throw_once(rng) for _ in range(6)]
