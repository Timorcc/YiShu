"""全量清洗：《易经》（盗版网站转录版）→ 清洗后文本 + 审计报告（2026-12-29）。

语料身份特殊：源出 TXT小说天堂（盗版小说站），全文被插入反爬混淆
水印 29+ 种变体、约 96 处——全角字母（wＷw）、拆字（小＿说txt天+堂）、
插入空白与符号（w w . xiao shuotxt. co m / 小说^t*xt-天.堂）、换分隔符
（www、xiaoshuotxt=com）。逐变体穷举正则打不完，**根治法 = 归一化后
判定**：全角→半角 + 去空白与标点，再匹配核心水印模式（小说txt天堂 /
xiaoshuotxt / txt天堂 等）。判定通过的整行删除（水印全部独占一行，
正文零混排——已全量验证：易学关键词在候选集零命中）。

完整性盘点（2026-12-29，入库决策的依据）：
- 六十四卦卦爻辞 + 彖传（64）/象传（443）/文言（2）：完整；
- 序卦传 / 杂卦传：有（书尾各一段）；
- **系辞上传/下传、说卦传：缺失**（标志性语句"天尊地卑""八卦成列"
  全文无）——本文件是"经+部分传"的删节版。

与既有清洗的关系（scripts/clean_corpus.py=增删卜易、clean_buzi.py=
卜筮正宗）：骨架同构（管道规则 + 行号审计 + 守恒校验），规则集按
本书特点独立实现。三本语料三套规则，正好覆盖三种典型噪声：
Word 排版残留 / 目录表格同构 / 盗版水印混淆。

用法：
    uv run python scripts/clean_yijing.py
产出：
    docs/corpus/易经.clean.txt
    docs/报告/cleaning_report_易经.md

验收硬指标（打印 + 报告）：
- 水印零残留：归一化模式在清洗后全文 0 命中
- 64 卦标题零丢失；彖曰/象曰/文言曰计数不减
- 正文汉字守恒（除删除行）；□ 缺字原样保留进报告
"""

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SRC = Path("docs/corpus/易经.txt")
DST = Path("docs/corpus/易经.clean.txt")
REPORT = Path("docs/报告/cleaning_report_易经.md")

# ---------------------------------------------------------------- 审计骨架（三脚本同构）


@dataclass
class CleaningReport:
    removed_lines: list[int] = field(default_factory=list)
    rule_stats: dict[str, int] = field(default_factory=dict)
    suspicious: list[tuple[int, str]] = field(default_factory=list)


Line = tuple[int, str]
RuleFn = Callable[[list[Line], "CleaningReport"], "list[Line]"]


# ---------------------------------------------------------------- 水印判定（归一化后匹配）


def _normalize_for_detect(s: str) -> str:
    """水印判定专用归一化：全角字母数字→半角、去空白、去标点/装饰符。

    混淆水印的花招全在"字符形态"层（全角、插字符、空格拆分），
    归一化后它们都坍缩成同一个核心串——模式匹配一发命中。
    """
    # 全角字母数字 → 半角（U+FF01~FF5E 区）
    out = []
    for ch in s:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            out.append(chr(code - 0xFEE0))
        else:
            out.append(ch)
    t = "".join(out)
    # 去全部空白与标点/装饰符号，只留字母数字汉字
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", t)


# 核心水印模式（对归一化后文本匹配）：全部要求含拉丁字母（txt/xiaoshuo）
# 或现代词"小说"——《易经》正文是文言，两者物理不可能出现，模式本身
# 已自带防误伤。护栏不再用"易学关键词表"：水印变体恰含"天堂"，
# 单字级"天"字表把水印当正文保护，P-019 根因。改用长度上限——
# 水印归一化后都短（≤40），正文长句天然豁免。
_WATERMARK_PAT = re.compile(r"小说txt天堂|txt天堂|xiaoshuotxt|小说天堂|小说t|大学生小说网|小说网|大学生小说|作品来自互联网|版权归作者")


def _is_watermark(line: str) -> bool:
    norm = _normalize_for_detect(line).lower()  # 水印变体大小写混杂（xiＡoshＵotxt），统一小写再匹配
    if not norm or len(norm) > 60:
        return False
    return bool(_WATERMARK_PAT.search(norm))


# 广告页/装饰行：书名页下方的整行广告（119 字）、纯长横线装饰
_AD_PAT = re.compile(r"TXT小说天堂|http|www\.xiaoshuotxt", re.I)
_DECOR_PAT = re.compile(r"^—{4,}$")


def _remove_watermarks(lines: list[Line], report: CleaningReport) -> list[Line]:
    """规则1：删水印行与广告/装饰行（全部整行独占，正文零混排）。"""

    def fn(text: str) -> "str | None":
        s = text.strip()
        if not s:
            return text
        if _DECOR_PAT.fullmatch(s):
            return None
        if _is_watermark(s):
            return None
        if _AD_PAT.search(s) and "易经" not in s:  # 广告行；书名行《易经》除外
            return None
        return text

    out: list[Line] = []
    for no, text in lines:
        new = fn(text)
        if new is None:
            report.removed_lines.append(no)
            report.rule_stats["remove_watermarks"] = report.rule_stats.get("remove_watermarks", 0) + 1
        else:
            out.append((no, new))
    return out


def _strip_bom_cr(lines: list[Line], report: CleaningReport) -> list[Line]:
    """规则0：剥 BOM、\r 归一。必须最先跑。"""

    def fn(text: str) -> str:
        new = text.lstrip("\ufeff")
        new2 = re.sub(r"[\x0c\x0b\r]", "", new)
        if new2 != text:
            report.rule_stats["strip_bom_cr"] = report.rule_stats.get("strip_bom_cr", 0) + 1
        return new2

    return [(no, fn(t)) for no, t in lines]


def _collect_missing_chars(lines: list[Line], report: CleaningReport) -> list[Line]:
    """规则2：OCR 缺字 □ 只报告不动文（宁漏勿错——缺字修复需对照原书）。"""
    for no, text in lines:
        if "□" in text:
            report.suspicious.append((no, f"OCR 缺字：{text.strip()[:40]}"))
    return lines


def _collapse_blank_runs(lines: list[Line], report: CleaningReport) -> list[Line]:
    """规则3：连续空行收敛为 1（盗版站排版空行极多，2265 行里近半是空行）。"""

    def is_blank(t: str) -> bool:
        return not t.strip()

    out: list[Line] = []
    prev_blank = False
    for no, text in lines:
        blank = is_blank(text)
        if blank and prev_blank:
            report.removed_lines.append(no)
            report.rule_stats["collapse_blank_runs"] = report.rule_stats.get("collapse_blank_runs", 0) + 1
            continue
        out.append((no, text))
        prev_blank = blank
    return out


_RULES: list[RuleFn] = [
    _strip_bom_cr,
    _remove_watermarks,
    _collect_missing_chars,
    _collapse_blank_runs,
]


# ---------------------------------------------------------------- 守恒校验


def _conservation_checks(raw: str, clean: str) -> list[str]:
    fails = []

    def n_zh(s: str) -> int:
        return len(re.findall(r"[\u4e00-\u9fff]", s))

    # 水印零残留——用**独立宽网**检查（不能复用删除逻辑，循环论证会
    # 连漏网一起漏，P-019 教训）：txt/天堂/小说/www/http/xiaoshuo 任何
    # 形态在清洗后全文应 0 命中（《易经》文言正文不含这些现代词）
    _WIDE_RESIDUE = re.compile(r"txt|天堂|小说|www|http|xiaoshuo|wＷ|Ｗw|Ｗww|wwＷ|网", re.I)
    resid = [t for t in clean.split("\n") if _WIDE_RESIDUE.search(t)]
    if resid:
        fails.append(f"水印残留 {len(resid)} 行（独立宽网），如 {resid[0].strip()[:30]!r}")
    # 64 卦标题零丢失
    gua = re.findall(r"^第[一二三四五六七八九十百]+卦", clean, re.M)
    if len(gua) != 64:
        fails.append(f"卦标题数 {len(gua)} ≠ 64")
    # 易传标志计数不减
    for key, n_raw in [("彖曰", 64), ("象曰", 443), ("文言曰", 2)]:
        if clean.count(key) < n_raw:
            fails.append(f"{key} {clean.count(key)} < 原文 {n_raw}")
    # 正文汉字守恒：扣除删除行汉字
    deleted_zh = 0
    raw_lines = raw.split("\n")
    for no in sorted(set(REMOVED_LINES_GLOBAL)):
        deleted_zh += n_zh(raw_lines[no - 1].rstrip("\r"))
    if n_zh(clean) + deleted_zh != n_zh(raw):
        fails.append(f"汉字不守恒：正文+删除 {n_zh(clean) + deleted_zh} ≠ 原文 {n_zh(raw)}")
    return fails


REMOVED_LINES_GLOBAL: list[int] = []  # main 里填，守恒校验用


def main() -> None:
    raw = SRC.read_text(encoding="utf-8-sig")
    lines: list[Line] = [(i, t.rstrip("\r")) for i, t in enumerate(raw.split("\n"), start=1)]
    report = CleaningReport()
    for rule in _RULES:
        lines = rule(lines, report)
    REMOVED_LINES_GLOBAL.extend(report.removed_lines)
    clean = "\n".join(t for _, t in lines) + "\n"

    fails = _conservation_checks(raw, clean)

    DST.write_text(clean, encoding="utf-8")
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with REPORT.open("w", encoding="utf-8") as f:
        f.write("# 《易经》清洗审计报告（2026-12-29）\n\n")
        f.write(f"- 原文：{SRC}（{len(raw)} 字符）\n")
        f.write(f"- 产出：{DST}（{len(clean)} 字符）\n")
        f.write(f"- 删除行数：{len(report.removed_lines)}（行号见下）\n")
        f.write(f"- 规则触发统计：{report.rule_stats}\n")
        f.write(f"- 存疑清单（OCR 缺字 □，只报告不动文）：{len(report.suspicious)} 条\n\n")
        f.write("## 删除行号\n\n")
        f.write(", ".join(map(str, report.removed_lines)) + "\n\n")
        f.write("## 存疑清单\n\n")
        for no, desc in report.suspicious:
            f.write(f"- L{no}: {desc}\n")
        f.write("\n## 完整性盘点\n\n")
        f.write("- 六十四卦卦爻辞+彖/象/文言：完整（64 卦标题、彖曰×64、象曰×443、文言曰×2）\n")
        f.write("- 序卦传/杂卦传：有\n")
        f.write("- **系辞上传/下传、说卦传：缺失**（本文件为删节版；补全需另找善本）\n\n")
        f.write("## 守恒校验\n\n")
        if fails:
            f.write("**失败**：\n\n")
            for x in fails:
                f.write(f"- {x}\n")
        else:
            f.write("全部通过：水印零残留、64 卦标题零丢失、易传计数不减、汉字守恒。\n")

    print(f"清洗完成：{DST}")
    print(f"原文 {len(raw)} → 清洗后 {len(clean)} 字符；删除 {len(report.removed_lines)} 行")
    print(f"规则统计：{report.rule_stats}")
    print(f"存疑（OCR 缺字）：{len(report.suspicious)} 条")
    if fails:
        print("守恒校验失败：")
        for x in fails:
            print(f"  ✗ {x}")
        sys.exit(1)
    print("守恒校验：全部通过")


if __name__ == "__main__":
    main()
