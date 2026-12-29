"""六爻排盘 CLI（阶段2 · 模块1 演示入口）。

三种用法：
  # 1. 手动输入排卦：逐爻报 单/拆/重/交（初爻→上爻），起卦时间公历/农历二选一
  uv run python scripts/cast_liuyao.py --manual "拆 拆 单 拆 拆 单" --date 2026-12-26
  uv run python scripts/cast_liuyao.py --manual "拆 拆 单 拆 拆 单" --lunar "2026-11-18"

  # 2. 在线摇卦：自动取当前时间（日干支/月建/旬空）+ 三铜钱随机六掷
  uv run python scripts/cast_liuyao.py --auto

  # 3. 卦名直达（复盘/与原书卦例比对用，非起卦方式）
  uv run python scripts/cast_liuyao.py --gua 艮为山 --day 癸亥 --month 未

时间口径：--date 公历 → 日干支；--lunar 农历（可加 --leap 标闰月）→ 先转公历；
--day/--month 直接给干支月建（原书卦例复盘口径，优先级最高）。
"""
import argparse
import re
from datetime import date

from core.divination.liuyao import ganzhi as gz
from core.divination.liuyao import lunar as lu
from core.divination.liuyao.caster import cast_coins, parse_manual
from core.divination.liuyao.installer import install, install_from_gua_name
from core.divination.liuyao.models import HexagramChart


def resolve_time(args) -> tuple[str | None, str | None]:
    """起卦时间 → (日干支, 月建)。优先级：--day > --date/--lunar > None。

    手动排卦时用户必须给时间之一（六神/旬空依赖日干支）；--auto 自动取当前。
    """
    solar: date | None = None
    if args.date:
        solar = _parse_gregorian(args.date)
    elif args.lunar:
        solar = _parse_lunar(args.lunar, args.leap)
    if args.day:
        day_gz = args.day.strip()
        gz.ganzhi_index(day_gz)  # 合法性校验（非法干支名抛 ValueError）
    elif solar is not None:
        day_gz = gz.day_ganzhi(solar)
    else:
        day_gz = None
    if args.month:
        month = args.month.strip().rstrip("月")
    elif solar is not None:
        month = gz.month_branch(solar)
    else:
        month = None
    return day_gz, month


def _parse_gregorian(text: str) -> date:
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text.strip())
    if not m:
        raise SystemExit(f"✗ 公历日期格式: {text!r}（应为 YYYY-MM-DD）")
    return date(int(m[1]), int(m[2]), int(m[3]))


def _parse_lunar(text: str, is_leap: bool) -> date:
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text.strip())
    if not m:
        raise SystemExit(f"✗ 农历日期格式: {text!r}（应为 YYYY-MM-DD，闰月加 --leap）")
    try:
        return lu.lunar_to_solar(int(m[1]), int(m[2]), int(m[3]), is_leap=is_leap)
    except ValueError as exc:
        raise SystemExit(f"✗ 农历日期无效：{exc}") from exc


def print_chart(chart: HexagramChart, meta: str) -> None:
    print(f"· {meta}")
    print(f"  {chart.summary()}")
    for ln in reversed(chart.lines):  # 原书排版：上爻在上
        print(f"  {ln.mark} {'世' if ln.is_shi else '应' if ln.is_ying else '　'}"
              f" {ln.spirit or '　　'} {ln.relative}{ln.branch}{ln.element}"
              f"{'  动→' + ln.bian_relative + ln.bian_branch + ln.bian_element if ln.bian_relative else ''}")


def _today() -> date:
    return date.today()


def main() -> None:
    args = parse_args()
    day_gz, month = resolve_time(args)

    if args.auto:
        coins = cast_coins()
        if day_gz is None:
            today = _today()
            day_gz = gz.day_ganzhi(today)
            month = month or gz.month_branch(today)
        chart = install(coins, day_ganzhi=day_gz, month=month)
        meta = f"在线摇卦 @ {lu.lunar_date_cn(_today())}（{' '.join(c.value for c in coins)}，初爻→上爻）"
    elif args.gua:
        moving = tuple(int(x) for x in args.moving.split(",")) if args.moving else ()
        chart = install_from_gua_name(args.gua, day_ganzhi=day_gz, month=month, moving_positions=moving)
        meta = f"卦名直达 {args.gua}" + (f" 动爻:{args.moving}" if args.moving else "")
    elif args.manual:
        try:
            coins = parse_manual(args.manual.split())
        except ValueError as exc:
            raise SystemExit(f"✗ {exc}") from exc
        if day_gz is None and not args.day:
            raise SystemExit("✗ 手动排卦需给起卦时间：--date 公历 / --lunar 农历 / --day 干支")
        chart = install(coins, day_ganzhi=day_gz, month=month)
        meta = f"手动排卦（{' '.join(c.value for c in coins)}，初爻→上爻）"
    else:
        print(__doc__)
        raise SystemExit(1)

    print_chart(chart, meta)
    print(f"  起卦时间：日 {day_gz or '—'} 月建 {month + '月' if month else '—'}"
          f" 旬空 {''.join(chart.xun_void) if chart.xun_void else '—'}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="六爻排盘（纯函数，阶段3 Agent 工具雏形）")
    mode = parser.add_argument_group("起卦方式（三选一）")
    mode.add_argument("--manual", help='逐爻输入，如 "拆 拆 单 拆 拆 单"（初爻→上爻）')
    mode.add_argument("--auto", action="store_true", help="在线摇卦：当前时间 + 随机六掷")
    mode.add_argument("--gua", help="卦名直达（复盘用），如 艮为山")
    mode.add_argument("--moving", help="动爻位（配合 --gua），如 4 或 3,5")
    time = parser.add_argument_group("起卦时间（手动排卦必给其一）")
    time.add_argument("--date", help="公历 YYYY-MM-DD")
    time.add_argument("--lunar", help='农历 YYYY-MM-DD（闰月加 --leap）')
    time.add_argument("--leap", action="store_true", help="标记 --lunar 的月份为闰月")
    time.add_argument("--day", help="日干支直达（复盘原书卦例），如 癸亥")
    time.add_argument("--month", help="月建直达，如 未 或 未月")
    return parser.parse_args()


if __name__ == "__main__":
    main()
