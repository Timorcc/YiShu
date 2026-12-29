"""卜筮正宗结构解析器：清洗后正文 → 五大块/节标题/重复组/卦例标记。

设计存档：docs/模块设计/03-章节解析structure.md 附（2026-12-30）。
核心原则与 core/corpus/structure.py（增删卜易版）同源——行号契约、
宁漏勿错（漏识别=节合并内容不丢；误识别=错切结构污染 SectionRef）、
行归属率按构造 100%、缺口与异常只报告不强制。

与增删卜易的结构差异（全部实测）：
- 无卷层，五大块（凡例启蒙/十八论/辟谬/黄金策/十八问答）；
- 标题四形态：十八论编号（无"章"字）、辟谬无编号、黄金策超短篇名、
  第N问——统一用"剥编号/后缀 + 验本体"两步法；
- 黄金策 10 个分篇出现两遍（电子版重复录入两个排版版本）——
  dup_group 如实标注，不删（两遍有内容差异，删除是入库阶段决策）；
- 卦例是 tab 表格式（占事/卦名/爻位盘面），起点标记 = ^占事\t 行。
"""

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------- 块锚点（双锚定界，P-018 套路）

# 五大块的起点锚（短行整匹配；实测五大块锚在 clean.txt 的行号见设计存档）
_BLOCK_ANCHORS: list[tuple[str, re.Pattern]] = [
    ("凡例", re.compile(r"^卜筮正宗凡例$")),
    ("启蒙节要", re.compile(r"^启蒙节要.*$")),
    ("十八论", re.compile(r"^十八论$")),
    ("黄金策直解", re.compile(r"^黄金策总断千金赋直解$")),
    ("十八问答", re.compile(r"^十八问答附占验$")),
]
# 辟谬群无大块标题——十八论区内的"辟/辨X之谬"标题自成一段；辟谬群
# 作为一个块由首个辟谬标题开启（解析器动态处理，见 _match_pimiu）。

# ---------------------------------------------------------------- 标题判定

# 十八论编号标题：X第N$（本体以 论/例/传/评/问答/定例 收尾——实测六种）
_LUN_TITLE = re.compile(
    r"^(?P<body>[^。：，；？！]{2,20}?(?:论|定例|正论|正传|评论|问答|逐位论))"
    r"第(?P<no>[一二三四五六七八九十百零又]+)$"
)
# 辟谬标题：[辟辨]X之谬（无编号）
_PIMIU_TITLE = re.compile(r"^[辟辨][^。：，；？！]{2,20}之谬$")
# 十八问：第N问：（问文在 tab 后，标题行整体归节标题——tab 后问文是标题的一部分）
_WEN_TITLE = re.compile(r"^第(?P<no>[一二三四五六七八九十]+)问[：:]")
# 黄金策分篇：超短行无标点（区段内判定——区间外不生效）
_HUANGJIN_TITLE = re.compile(r"^[^。：，；？！\t\s]{2,6}$")

# 世应论用神第二 等目录里出现但正文实测未见的标题——不假设存在，
# 识别到什么就是什么，缺口进报告（增删卜易 P-004 口径）。
_CN_NUM: dict[str, int] = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "零": 0}


def _cn_to_int(s: str) -> int:
    s = s.replace("又", "").replace("零", "")
    if not s:
        return -1
    if "百" in s:
        head, _, rest = s.partition("百")
        return (_CN_NUM[head] * 100 if head else 100) + (_cn_to_int(rest) if rest else 0)
    if "十" in s:
        a, _, b = s.partition("十")
        return (_CN_NUM[a] * 10 if a else 10) + (_CN_NUM[b] if b else 0)
    return _CN_NUM.get(s, -1)


# ---------------------------------------------------------------- 数据结构


@dataclass
class Section:
    """一节：行号区间 [start_line, end_line]（1-based 闭区间，对齐 clean.txt）。"""

    order: int  # 全局识别顺序
    block: str  # 所属块（凡例/启蒙节要/十八论/辟谬/黄金策直解/十八问答）
    kind: str  # 形态：lun(论编号)/pimiu(辟谬)/huangjin(分篇)/wen(问答)/anchor(块锚)
    title: str  # 完整标题行
    display_no: str  # 原文编号串（无编号形态为空串）
    base_no: int  # 解析基准号（无编号为 -1）
    start_line: int
    end_line: int
    dup_group: str | None = None  # 黄金策重复组（"求名"两遍同组；其余 None）
    case_starts: list[int] = field(default_factory=list)  # 表格式卦例起点行号


@dataclass
class Block:
    name: str
    start_line: int
    end_line: int
    sections: list[Section] = field(default_factory=list)


@dataclass
class BuziStructureReport:
    n_sections: int = 0
    per_block: dict[str, int] = field(default_factory=dict)  # 块名 → 节数
    numbering_gaps: list[str] = field(default_factory=list)  # "第N"缺口（十八论 1..18 口径）
    numbering_dups: dict[int, list[str]] = field(default_factory=dict)  # 同号标题
    dup_pairs: list[tuple[str, int, int]] = field(default_factory=list)  # (组名, 一遍行, 二遍行)
    n_cases: int = 0
    line_coverage: float = 0.0
    cross_refs: list[tuple[int, str]] = field(default_factory=list)  # 疑似标题未识别的短行


@dataclass
class BuziStructureResult:
    blocks: list[Block]
    sections: list[Section]  # 全局展平（下游分片直接消费）
    report: BuziStructureReport


# ---------------------------------------------------------------- 解析器


class BuziStructureParser:
    """parse(卜筮正宗 clean 全文) → BuziStructureResult。

    单次线性扫描。块锚点开新块；块内按四形态判节标题；黄金策分篇的
    重复组用"标题名相同即同组"标注（实测 10 组，两遍排布连续：一遍
    区 1226~1955、二遍区 1956~2289）。
    """

    def parse(self, text: str) -> BuziStructureResult:
        lines = text.split("\n")
        blocks: list[Block] = []
        sections: list[Section] = []
        cross_refs: list[tuple[int, str]] = []
        current_block = "凡例"  # 首块锚点之前的行归凡例（书名/凡例区头）
        huangjin_zone = False  # 黄金策区段内才启用超短行标题判定
        dup_seen: dict[str, int] = {}  # 黄金策分篇名 → 首见 order（重复组标注用）

        for lineno, raw in enumerate(lines, start=1):
            line = raw.rstrip()
            s = line.strip()
            if not s:
                continue

            # 块锚点（优先级最高）
            hit_block = next((name for name, pat in _BLOCK_ANCHORS if pat.match(s)), None)
            if hit_block is not None and (not blocks or blocks[-1].name != hit_block or hit_block == "凡例"):
                # 凡例锚只在最开始生效一次（避免书名重复触发）
                if hit_block == "凡例" and blocks:
                    pass  # 已过凡例区，忽略
                else:
                    # 块锚行 = 前块最后一节的边界（先闭合）+ 本块"块前导"节起点。
                    # 前导节承载锚行到第一个节标题之间的正文（黄金策的总断
                    # 千金赋全文就是这种——没有前导节它会被下一个节标题
                    # 错误闭合到前块尾节上，实测块边界重叠 bug）。
                    if sections:
                        sections[-1].end_line = lineno - 1
                    current_block = hit_block
                    if hit_block == "黄金策直解":
                        huangjin_zone = True
                    if hit_block == "十八问答":
                        huangjin_zone = False
                    blocks.append(Block(name=hit_block, start_line=lineno, end_line=lineno))
                    anchor = Section(
                        order=len(sections),
                        block=hit_block,
                        kind="anchor",
                        title=s,
                        display_no="",
                        base_no=-1,
                        start_line=lineno,
                        end_line=lineno,  # 占位，下一节标题/下一块锚处闭合
                    )
                    sections.append(anchor)
                    blocks[-1].sections.append(anchor)
                    continue

            heading = self._match_heading(s, huangjin_zone)
            if heading is not None:
                kind, title, display_no = heading
                block_name = current_block
                if kind == "pimiu":
                    block_name = "辟谬"  # 辟谬群动态开块（在十八论区内自成一块）
                    if not blocks or blocks[-1].name != "辟谬":
                        blocks.append(Block(name="辟谬", start_line=lineno, end_line=lineno))
                sec = Section(
                    order=len(sections),
                    block=block_name,
                    kind=kind,
                    title=title,
                    display_no=display_no,
                    base_no=_cn_to_int(display_no) if display_no else -1,
                    start_line=lineno,
                    end_line=lineno,  # 占位，下一节标题处闭合
                )
                if kind == "huangjin":
                    # 重复组：同名分篇第二次出现 → 两节都标组名
                    if title in dup_seen:
                        first = sections[dup_seen[title]]
                        first.dup_group = title
                        sec.dup_group = title
                    else:
                        dup_seen[title] = len(sections)
                if sections:
                    sections[-1].end_line = lineno - 1
                sections.append(sec)
                if blocks and blocks[-1].name == block_name:
                    blocks[-1].sections.append(sec)
                continue

            # 表格式卦例起点
            if line.startswith("占事\t") or s.startswith("占事\t"):
                if sections:
                    sections[-1].case_starts.append(lineno)
                continue

            # 疑似标题但未识别的短行 → cross_refs（人工核对）
            if len(s) <= 10 and "论" in s and not any(c in s for c in "。：，；？！"):
                if self._match_heading(s, huangjin_zone) is None:
                    cross_refs.append((lineno, s))

        # 收尾：最后一节闭合到文件尾；首节前归首节头（100% 归属）
        if sections:
            sections[-1].end_line = len(lines)
            if sections[0].start_line > 1:
                sections[0].start_line = 1
        for blk in blocks:
            blk.end_line = max((sec.end_line for sec in blk.sections), default=blk.start_line)

        report = self._build_report(sections, cross_refs, len(lines))
        return BuziStructureResult(blocks=blocks, sections=sections, report=report)

    def _match_heading(self, s: str, huangjin_zone: bool) -> tuple[str, str, str] | None:
        """返回 (kind, title, display_no)；非标题返回 None。

        四形态按优先级：问答 > 十八论编号 > 辟谬 > 黄金策分篇。
        宁少勿多：黄金策超短行判定仅在区段内启用（区外表格行/六神名
        短行满天飞，一律不判）。
        """
        m = _WEN_TITLE.match(s)
        if m:
            # 问文含在标题行里（tab 后整行是问文），完整保留
            return "wen", s, m.group("no")
        m = _LUN_TITLE.match(s)
        if m:
            return "lun", s, m.group("no")
        if _PIMIU_TITLE.match(s):
            return "pimiu", s, ""
        if huangjin_zone and _HUANGJIN_TITLE.match(s):
            return "huangjin", s, ""
        return None

    def _build_report(self, sections: list[Section], cross_refs: list[tuple[int, str]], n_lines: int) -> BuziStructureReport:
        per_block: dict[str, int] = {}
        for sec in sections:
            per_block[sec.block] = per_block.get(sec.block, 0) + 1
        # 十八论缺口：1..18 中未见编号（十八问独立编号不混入）
        lun_nos = sorted(sec.base_no for sec in sections if sec.kind == "lun" and sec.base_no > 0)
        gaps = [f"第{i}" for i in range(1, 19) if i not in lun_nos]
        dups: dict[int, list[str]] = {}
        seen: dict[int, list[str]] = {}
        for sec in sections:
            if sec.kind == "lun" and sec.base_no > 0:
                seen.setdefault(sec.base_no, []).append(sec.title)
        for no, titles in seen.items():
            if len(titles) > 1:
                dups[no] = titles
        pairs: list[tuple[str, int, int]] = []
        by_group: dict[str, list[Section]] = {}
        for sec in sections:
            if sec.dup_group:
                by_group.setdefault(sec.dup_group, []).append(sec)
        for gname, secs in by_group.items():
            if len(secs) == 2:
                pairs.append((gname, secs[0].start_line, secs[1].start_line))
        n_cases = sum(len(sec.case_starts) for sec in sections)
        covered = sum(sec.end_line - sec.start_line + 1 for sec in sections)
        return BuziStructureReport(
            n_sections=len(sections),
            per_block=per_block,
            numbering_gaps=gaps,
            numbering_dups=dups,
            dup_pairs=pairs,
            n_cases=n_cases,
            line_coverage=(covered / n_lines) if n_lines else 1.0,
            cross_refs=cross_refs,
        )
