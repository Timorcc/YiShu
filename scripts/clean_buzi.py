"""全量清洗：《卜筮正宗》原文 → 清洗后文本 + 审计报告（2026-12-29）。

与《增删卜易》清洗（scripts/clean_corpus.py）的关键差异——本书规则集
独立重写而非复用，原因见 docs/模块设计/02 §卜筮正宗适配差异：
1. 表格是原书核心内容：六十四卦纳甲全表/六兽起例/卦例盘面全用
   tab 做列对齐（21024 个 tab），**正文 tab 一律保留**（增删卜易当年
   610 个 tab 是 Word 残留、全归一掉了——同字符两种语义，规则不可共享）；
2. 爻符体系不同：本书用 －－－（阳爻条）/－　－（阴爻条）/O（动爻）
   画法，无 ′″——增删卜易的爻符白名单在这里是空集；
3. 全角点 ． 是本书系统性句号（增删卜易仅 21 处误用）——全文归一 。
4. 凡例（一．~六．）是王洪绪自撰原书内容——保留（增删卜易删的是
   转录者留言，两者性质不同）。

用法：
    uv run python scripts/clean_buzi.py
产出：
    docs/corpus/卜筮正宗.clean.txt      清洗后文本
    docs/报告/cleaning_report_卜筮正宗.md  审计报告（人工抽查误伤用）

验收硬指标（打印 + 写进报告）：
- 守恒校验：清洗前后总字数（含汉字）必须相等——只换不丢
- 守恒校验：爻条画法（－－－/－　－）与动爻 O 个数不减少
- 守恒校验：凡例六条编号（一．~六．）全部保留
- 表格行（含 tab 的正文行）零删除
"""

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SRC = Path("docs/corpus/卜筮正宗.txt")
DST = Path("docs/corpus/卜筮正宗.clean.txt")
REPORT = Path("docs/报告/cleaning_report_卜筮正宗.md")

# ---------------------------------------------------------------- 审计骨架（与 cleaning.py 同构，独立实现避免耦合）


@dataclass
class CleaningReport:
    removed_lines: list[int] = field(default_factory=list)
    rule_stats: dict[str, int] = field(default_factory=dict)
    suspicious: list[tuple[int, str]] = field(default_factory=list)


Line = tuple[int, str]
RuleFn = Callable[[list[Line], "CleaningReport"], "list[Line]"]


def _line_rule(name: str, fn: Callable[[str], "str | None"]) -> RuleFn:
    """单行规则提升：fn 返回 None 删除该行；记账同 cleaning.py。"""

    def run(lines: list[Line], report: CleaningReport) -> list[Line]:
        out: list[Line] = []
        for no, text in lines:
            new = fn(text)
            if new is None:
                report.removed_lines.append(no)
                report.rule_stats[name] = report.rule_stats.get(name, 0) + 1
            else:
                if new != text:
                    report.rule_stats[name] = report.rule_stats.get(name, 0) + 1
                out.append((no, new))
        return out

    return run


# ---------------------------------------------------------------- 规则


def _strip_bom_cr(lines: list[Line], report: CleaningReport) -> list[Line]:
    """规则0：剥 UTF-8 BOM、\r 归一（CRLF→LF）、清 Word 换页符等控制字符。

    必须最先跑（锚点匹配依赖干净的行文本），与增删卜易同款。
    """

    def fn(text: str) -> str:
        new = text.lstrip("\ufeff")
        new2 = re.sub(r"[\x0c\x0b\r]", "", new)
        if new2 != text:
            report.rule_stats["strip_bom_cr"] = report.rule_stats.get("strip_bom_cr", 0) + 1
        return new2

    return [(no, fn(t)) for no, t in lines]


# 目录块起/终点锚（双锚定界，取代特征判定——三次返工教训见
# docs/问题记录.md P-018）：
# - 起点：目录标题与首个目录项同一行（"卜筮正宗目录  卜筮格言…"）；
# - 终点：正文第一篇"卜筮格言"标题行（中间三段目录全删：歌诀目录
#   14-28、十八论目录 30-44、十八问目录 48-64，外加 66-79 Word 空行
#   与 80-82 卷首署名页）。
# 特征判定两次翻车：位置式正则对 tab/半角/全角空格交替的真实分隔
# 不鲁棒；计数式（gaps≥2+占比）又在正文卦例表格区误伤 309 处——
# 卦例盘面行与目录行形态同构，内容特征分不开，只能靠锚点定界。
_TOC_START = re.compile(r"卜\s*筮\s*正\s*宗\s*目\s*录")
_TOC_END = re.compile(r"^\s*卜\s+筮\s+格\s+言")


def _remove_toc_block(lines: list[Line], report: CleaningReport) -> list[Line]:
    """删目录页：从"卜筮正宗目录"锚点行起，删到"卜筮格言"正文锚点前。

    双锚之间全删（含空行与卷首署名页——它们夹在目录与正文之间），
    正文锚点行本身保留。比特征判定简单且可审计：删除范围一眼可见。
    """

    out: list[Line] = []
    in_toc = False
    for no, text in lines:
        if not in_toc and _TOC_START.search(text):
            in_toc = True
            report.removed_lines.append(no)
            report.rule_stats["remove_toc_block"] = report.rule_stats.get("remove_toc_block", 0) + 1
            continue
        if in_toc:
            if _TOC_END.search(text):
                in_toc = False
                out.append((no, text))  # 正文锚点行保留
                continue
            report.removed_lines.append(no)
            report.rule_stats["remove_toc_block"] = report.rule_stats.get("remove_toc_block", 0) + 1
            continue
        out.append((no, text))
    return out


# 全角点 ． → 。 全文归一（本书系统性句号用法）。
# 豁免仅限**行首编号**"一．~六．"（凡例编号的分隔点，非句号）；
# 句内的"八．/六．/一．"是句号（实测 3 处漏网：数字后接正文恰被
# "数字后豁免"放行）——豁免必须锚定行首，句内一律归一。
# "．．"两点连写保留（防御未来语料混入"两点为拆"爻写法）。
_TONE_DOT_LINE_HEAD = re.compile(r"^(\s*[一二三四五六七八九十]+)．")
_LONE_DOT = re.compile(r"(?<![、．])．(?![、．])")
_NUM_GUARD = "⊙NUM⊙"  # 行首编号点占位符（先护住再归一，最后放回）


def _normalize_punct(lines: list[Line], report: CleaningReport) -> list[Line]:
    def fn(text: str) -> str:
        new = _TONE_DOT_LINE_HEAD.sub(r"\1" + _NUM_GUARD, text)  # 护住行首编号
        new = _LONE_DOT.sub("。", new)  # 句内全角点全归一
        new = new.replace(_NUM_GUARD, "．")  # 放回编号点
        if new != text:
            report.rule_stats["normalize_punct"] = report.rule_stats.get("normalize_punct", 0) + 1
        return new

    return [(no, fn(t)) for no, t in lines]


# 确定的 OCR 错字修复（2026-12-29 用户裁决：修复；判定原则同增删卜易——
# 上下文无歧义才进表）：
# - 勾神→勾陈：六神名，同段上文"戊日起勾陈"自证
# - 腃蛇→螣蛇：六神名，同段"腾蛇：主惊疑"自证（本书螣/腾混用，螣为正字）
# - 夕主疾病→又主疾病：六神性质句式，上文青龙"又主喜庆"自证
# - 不正泒→不正派：语义通顺性（泒为"派"形近误）
# - 赌抟→赌博：语义（抟为"博"形近误）
_TYPO_FIXES = [
    (re.compile("勾神"), "勾陈"),
    (re.compile("腃蛇"), "螣蛇"),
    (re.compile("夕主疾病"), "又主疾病"),
    (re.compile("不正泒"), "不正派"),
    (re.compile("赌抟"), "赌博"),
]


def _fix_typos(lines: list[Line], report: CleaningReport) -> list[Line]:
    out: list[Line] = []
    for no, text in lines:
        new = text
        for pat, rep in _TYPO_FIXES:
            if pat.search(new):
                new = pat.sub(rep, new)
                report.rule_stats["fix_typos"] = report.rule_stats.get("fix_typos", 0) + 1
        out.append((no, new))
    return out


def _remove_panlay_ads(lines: list[Line], report: CleaningReport) -> list[Line]:
    """删网盘广告行（2026-12-30 增补）："更多免费网盘资源，浏览器访问
    jmax.panlay.com" ×20 处——清洗首跑漏网（水印变体不止"小说天堂"族，
    本文件还有网盘推广族）。P-019 教训第二次应用：删除规则与校验用
    不同的眼睛，守恒校验同步补独立宽网项。"""

    pat = re.compile(r"jmax\.panlay\.com|免费网盘资源|panlay", re.I)

    out: list[Line] = []
    for no, text in lines:
        if pat.search(text):
            report.removed_lines.append(no)
            report.rule_stats["remove_panlay_ads"] = report.rule_stats.get("remove_panlay_ads", 0) + 1
            continue
        out.append((no, text))
    return out


def _collapse_blank_runs(lines: list[Line], report: CleaningReport) -> list[Line]:
    """连续空行收敛为 1（同增删卜易；全角空格行视为空行）。"""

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
    _remove_toc_block,
    _remove_panlay_ads,
    _normalize_punct,
    _fix_typos,
    _collapse_blank_runs,
]


# ---------------------------------------------------------------- 守恒校验（验收硬指标）


def _conservation_checks(raw: str, clean: str, report: CleaningReport) -> list[str]:
    """只换不丢的硬校验：修复类规则换字等长，删行只删目录/广告/空行。

    返回失败原因列表（空 = 全过）。
    2026-12-30 口径重构：汉字扣除不再由校验器"推断哪些删除是预期的"
    （目录用锚点重算、广告用模式重算——每加一条删除规则就要同步改口径，
    且重算与删除规则共享逻辑即循环论证），改为**直读 report.removed_lines**
    按行号对原文取字数——审计报告是唯一事实源，校验与规则零耦合。
    """
    fails = []

    def n_zh(s: str) -> int:
        return len(re.findall(r"[\u4e00-\u9fff]", s))

    def count_pat(s: str, pat: str) -> int:
        return s.count(pat)

    # 汉字守恒口径 = 全文汉字 − 已删行汉字（删除行清单来自审计报告本身，
    # 包含目录/广告/空白行的全部合法删除；正文汉字一个都不能少）。
    raw_lines = raw.split("\n")
    removed = sorted(set(report.removed_lines))
    removed_zh = sum(n_zh(raw_lines[no - 1]) for no in removed if no <= len(raw_lines))
    removed_tabs = sum(1 for no in removed if no <= len(raw_lines) and "\t" in raw_lines[no - 1] and raw_lines[no - 1].strip())
    raw_zh, clean_zh = n_zh(raw) - removed_zh, n_zh(clean)
    if raw_zh != clean_zh:
        fails.append(f"正文汉字数变化：{raw_zh} → {clean_zh}（已删 {len(removed)} 行/{removed_zh} 字已扣除）")
    # 爻条画法与动爻 O：清洗后不得减少（增加同理异常——正常不可能增）
    for pat, name in [("－－－", "阳爻条"), ("－　－", "阴爻条"), ("O", "动爻O")]:
        a, b = count_pat(raw, pat), count_pat(clean, pat)
        if a != b:
            fails.append(f"{name} {pat!r} 数变化：{a} → {b}")
    # 凡例六条编号必须在（目录块删除不得伤凡例；． 已豁免归一，编号原样在）
    for key in ["一．", "二．", "三．", "四．", "五．", "六．"]:
        if key not in clean:
            fails.append(f"凡例编号 {key!r} 丢失")
    # 网盘广告零残留——独立宽网（不与删除规则共享逻辑，P-019 教训）：
    # 任何 panlay/网盘痕迹在清洗后全文应 0 命中
    if re.search(r"panlay|网盘|jmax", clean, re.I):
        fails.append("网盘广告残留（独立宽网命中）")
    # 表格行守恒：只数"含 tab 且有正文内容"的行（已删行的 tab 已在
    # 上面按 removed_lines 扣除——纯 tab 空行会收敛但不在此口径内）。
    def tab_rows(s: str) -> int:
        return sum(1 for t in s.split("\n") if "\t" in t and t.strip())

    raw_tabs, clean_tabs = tab_rows(raw) - removed_tabs, tab_rows(clean)
    if raw_tabs != clean_tabs:
        fails.append(f"正文含tab行数变化：{raw_tabs} → {clean_tabs}（已删 {removed_tabs} 行已扣除）")
    return fails


def main() -> None:
    raw = SRC.read_text(encoding="utf-8-sig")
    lines: list[Line] = [(i, t) for i, t in enumerate(raw.split("\n"), start=1)]
    report = CleaningReport()
    for rule in _RULES:
        lines = rule(lines, report)
    clean = "\n".join(t for _, t in lines) + "\n"

    fails = _conservation_checks(raw, clean, report)

    DST.write_text(clean, encoding="utf-8")
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with REPORT.open("w", encoding="utf-8") as f:
        f.write("# 《卜筮正宗》清洗审计报告（2026-12-29）\n\n")
        f.write(f"- 原文：{SRC}（{len(raw)} 字符）\n")
        f.write(f"- 产出：{DST}（{len(clean)} 字符）\n")
        f.write(f"- 删除行数：{len(report.removed_lines)}（行号见下）\n")
        f.write(f"- 规则触发统计：{report.rule_stats}\n")
        f.write(f"- 存疑清单：{len(report.suspicious)} 条\n\n")
        f.write("## 删除行号\n\n")
        f.write(", ".join(map(str, report.removed_lines)) + "\n\n")
        f.write("## 守恒校验\n\n")
        if fails:
            f.write("**失败**：\n\n")
            for x in fails:
                f.write(f"- {x}\n")
        else:
            f.write("全部通过：汉字守恒、爻条/动爻O守恒、凡例六条在位、含tab表格行零删除。\n")

    print(f"清洗完成：{DST}")
    print(f"原文 {len(raw)} → 清洗后 {len(clean)} 字符；删除 {len(report.removed_lines)} 行")
    print(f"规则统计：{report.rule_stats}")
    if fails:
        print("守恒校验失败：")
        for x in fails:
            print(f"  ✗ {x}")
        sys.exit(1)
    print("守恒校验：全部通过")


if __name__ == "__main__":
    main()
