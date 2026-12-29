"""章节解析器：清洗后正文 → 卷/章/卦例三层目录树（阶段1 · 任务#2）。

为什么需要结构层（设计文档 docs/模块设计/03-章节解析structure.md）：
- #4 chunking 的 chapter 策略需要章边界做切分锚点；
- 检索引用出处（SectionRef：卷/章）的数据在这里生产——入库后无法事后补；
- 结构 = "每个字符的归属地图"：任何行必须属于且仅属于一个卷+章。

设计核心（全部来自全量侦察，非抽样推断）：

1. 章标题判定三条件（宁少勿多——漏识别只是章合并、内容不丢；
   误识别会错切结构、污染所有下游 SectionRef）：
   a) 短行（≤30 字）：长句叙述天然排除；
   b) 以 (章|图)第?[一二三四五六七八九十百零又]+ 结尾：数字编号结尾硬性
      排除"身命子孙章同断"类交叉引用、"暗动章注解极明"类正文；
   c) 不以 。？！ 结尾：排除"详空亡论章。"类行内引用。
   变体覆盖（全量实测八种）：图类（卦象图第二）、又编号（四时旺相章第又十五，
   原书同号复用体例——P-004 教训，"又"字必须保留）、长标题含逗号（面圣书，
   叩阍献策条陈劾奉章第六十二）、缺"第"（鬼神章一百二）、书名号（《星煞章》
   第三十三）、含"零"（病源章第一百零一）。

2. 原书编号不连续、有同号复用——**不假设序列连续**：display_no 忠实原文
   （"又十五"/"一百二"），base_no 解析基准数字仅用于缺口统计；
   缺口与重复全部进报告，人工对照原书目录裁决。

3. 卦例是起点标记而非精确容器：起点之间的文本自然归属当前段落，
   精确边界交给 #4 chapter chunker（它有分片上下文）；
   正则要求完整干支（[地支]月[天干][地支]日占），天然排除侦察发现的
   误报样本："午月午日占卦"（午非天干）、"巳午月日占卦"（日前是月）。

4. 行归属率按构造为 100%：卷之间/章之间的每一行都必须落进某个章
   （卷首章前归"卷前导"伪章），缺失即 bug 即验收失败。
"""
import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------- 判定模式

# 卷锚点：行首即"增删卜易卷之N"（"卷之四终"是卷四收尾行，同锚点处理）
_VOLUME_ANCHOR = re.compile(r"^增删卜易卷之[一二三四五]终?$")

# 章标题尾缀：数字编号（可带"第"前缀，"又"是原书同号复用体例）。
# 编号必须位于行尾——排除"身命子孙章同断"类交叉引用（数字结尾才可能
# 是标题行）。"零"覆盖"第一百零一"。
_NO_SUFFIX = re.compile(r"第?(?P<no>[一二三四五六七八九十百零又]+)$")

# 标题本体（编号剥除后剩余部分）：必须以"章"或"图"结尾；本体内部可有
# 逗号（长标题变体）与书名号（《星煞章》——编号跟在》后）。
_HEAD_BODY = re.compile(r"^(?P<body>[^。；：？！]{1,26})(?:》)?$")
_BODY_END = ("章", "图")

# 卦例起点：地支月 + 完整干支日 + "占"。允许行首/断句符/常见引导词（如/例/盖/
# 昔/又）之后出现。保守优先：漏几个起点无损大局，误报会把正文错标成卦例。
_CASE_START_RE = re.compile(
    r"(?:^|[。：；]|[如例盖昔又][：]?\s*)"
    r"[子丑寅卯辰巳午未申酉戌亥]月"
    r"[甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]日占"
)

# 中文数字 → 阿拉伯（基准号；"又"视为前缀修饰、剥离后解析）
_CN_NUM: dict[str, int] = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "零": 0}


def _cn_to_int(s: str) -> int:
    """中文数字串 → int。支持 一/十/二十/一百二/一百零一/又十五（剥又）。

    "零"是占位记法（一百零一 = 100+1），解析前剥掉；"又"是原书同号
    复用前缀，同样剥掉后按基准号解析。递归：百段+十段+个段。
    """
    s = s.replace("又", "").replace("零", "")
    if not s:
        return -1
    if "百" in s:
        head, _, rest = s.partition("百")
        base = (_CN_NUM[head] * 100) if head else 100
        return base + (_cn_to_int(rest) if rest else 0)
    if "十" in s:
        a, _, b = s.partition("十")
        return (_CN_NUM[a] * 10 if a else 10) + (_CN_NUM[b] if b else 0)
    return _CN_NUM.get(s, -1)


# ---------------------------------------------------------------- 数据结构


@dataclass
class Chapter:
    """一个章：行号区间 [start_line, end_line]（1-based，闭区间，对齐 clean.txt）。"""

    order: int  # 全局识别顺序（0-based）
    display_no: str  # 原文编号串（"第十五"/"又十五"/"一百二"），引用出处用它
    base_no: int  # 解析基准号（又十五→15），仅缺口统计用
    title: str  # 完整标题行（如"四时旺相章第又十五"）
    juan: str  # 所属卷名（"卷之一"）
    start_line: int
    end_line: int  # 下一章标题行 - 1 / 卷末行
    case_starts: list[int] = field(default_factory=list)

    @property
    def title_text(self) -> str:
        """纯标题文本（去编号）：供 SectionRef.chapter 与检索元数据用。"""
        m = re.match(r"^(.*?)(?:章|图)", self.title)
        return m.group(1) if m else self.title


@dataclass
class Volume:
    juan: str  # "卷之一"
    start_line: int
    end_line: int
    chapters: list[Chapter] = field(default_factory=list)


@dataclass
class StructureReport:
    n_chapters: int = 0
    numbering_gaps: list[int] = field(default_factory=list)  # base_no 缺口（1..max）
    numbering_dups: dict[int, list[str]] = field(default_factory=dict)  # 同号标题清单
    variants: list[tuple[int, str]] = field(default_factory=list)  # 变体标题（行号, 标题）
    cross_refs: list[tuple[int, str]] = field(default_factory=list)  # 疑似非标题的含章短行
    n_cases: int = 0
    line_coverage: float = 0.0  # 行归属率（构造保证 100%）


@dataclass
class StructureResult:
    volumes: list[Volume]
    chapters: list[Chapter]  # 全局顺序展平（#4 chunking 直接消费）
    report: StructureReport


# ---------------------------------------------------------------- 解析器


class StructureParser:
    """parse(清洗后全文) → StructureResult。

    单次线性扫描（O(n)）：逐行匹配卷锚点/章标题/卦例起点，边扫边建树；
    行号与 clean.txt 1-based 对齐，供 #4 分片与审计报告交叉引用。
    """

    MAX_HEADING_LEN = 30  # 章标题行长上限（侦察最长 19 字 + 余量）

    def parse(self, text: str) -> StructureResult:
        lines = text.split("\n")
        volumes: list[Volume] = []
        chapters: list[Chapter] = []
        cross_refs: list[tuple[int, str]] = []
        pending_volume: Volume | None = None  # 当前卷（卷锚点行之前的行归"卷前导"）

        for lineno, raw in enumerate(lines, start=1):
            line = raw.strip()
            if not line:
                continue  # 空行也归属当前章（end_line 区间覆盖它）
            if _VOLUME_ANCHOR.match(line):
                if line.endswith("终"):
                    # "增删卜易卷之四终" = 卷四收尾行，不开新卷；归当前章尾
                    continue
                juan = line.replace("增删卜易", "").strip()  # "卷之一"
                pending_volume = Volume(juan=juan, start_line=lineno, end_line=lineno, chapters=[])
                volumes.append(pending_volume)
                continue
            heading = self._match_heading(line)
            if heading is not None:
                if pending_volume is None:
                    pending_volume = Volume(juan="卷前导", start_line=1, end_line=lineno, chapters=[])
                    volumes.append(pending_volume)
                full_title, display_no = heading  # 完整标题行（引用出处用它）
                ch = Chapter(
                    order=len(chapters),
                    display_no=display_no,
                    base_no=_cn_to_int(display_no),
                    title=full_title,
                    juan=pending_volume.juan,
                    start_line=lineno,
                    end_line=lineno,  # 占位，下一章标题处闭合
                )
                if chapters:
                    chapters[-1].end_line = lineno - 1  # 前一章在这里闭合
                chapters.append(ch)
                pending_volume.chapters.append(ch)
                continue
            # 卦例起点标记
            if _CASE_START_RE.search(line):
                if chapters:
                    chapters[-1].case_starts.append(lineno)
            # 疑似标题但未匹配的短含章行 → cross_refs 供人工核对
            if ("章" in line or "图" in line) and len(line) <= 12 and not any(c in line for c in "：。，；？！曰"):
                if self._match_heading(line) is None:
                    cross_refs.append((lineno, line))

        # 收尾：最后一章的 end_line = 最后一行；卷锚点行归前一章尾（它是前卷
        # 的收尾行）；首章之前若有正文行（卷前导），归首章（保证 100% 归属）。
        if chapters:
            chapters[-1].end_line = len(lines)
            first_start = chapters[0].start_line
            if first_start > 1:
                chapters[0].start_line = 1  # 卷前导行（如卷一锚点行自身）归首章头
        for vol in volumes:
            vol.end_line = max((c.end_line for c in vol.chapters), default=vol.start_line)

        report = self._build_report(chapters, cross_refs, len(lines))
        # 空文本 / 全空行：无内容即无归属需求，视为全覆盖（真实语料非空，
        # 此分支仅为空输入的确定性）
        if not any(line.strip() for line in lines):
            report.line_coverage = 1.0
        return StructureResult(volumes=volumes, chapters=chapters, report=report)

    def _match_heading(self, line: str) -> tuple[str, str] | None:
        """返回 (完整标题行, display_no)；不是章标题返回 None。三条件判定。

        判定思路是"剥尾巴再验本体"（比一条巨型正则可维护）：
        1) 行长 ≤ 上限，不以 。？！ 结尾（正文句/行内引用排除）；
        2) 行尾剥出中文数字编号（编号必须在最后——"同断"类交叉引用天然排除）；
        3) 剩余本体以 章/图 收尾（允许 《…》 包裹与内部逗号）。
        """
        if len(line) > self.MAX_HEADING_LEN:
            return None
        if line.endswith(("。", "？", "！")):
            return None
        m = _NO_SUFFIX.search(line)
        if m is None:
            return None
        body = line[: m.start()].rstrip("》").rstrip()
        if not body.endswith(_BODY_END):
            return None
        bm = _HEAD_BODY.match(body)
        if bm is None:
            return None
        return line, m.group("no")

    def _build_report(self, chapters: list[Chapter], cross_refs: list[tuple[int, str]], n_lines: int) -> StructureReport:
        base_nos = [c.base_no for c in chapters if c.base_no > 0]
        gaps = [i for i in range(1, max(base_nos) + 1) if i not in set(base_nos)] if base_nos else []
        dups: dict[int, list[str]] = {}
        seen: dict[int, list[str]] = {}
        for c in chapters:
            if c.base_no > 0:
                seen.setdefault(c.base_no, []).append(c.title)
        for no, titles in seen.items():
            if len(titles) > 1:
                dups[no] = titles
        variants = [
            (c.start_line, c.title)
            for c in chapters
            if ("又" in c.display_no or "图" in c.title or "零" in c.display_no or "《" in c.title or "，" in c.title or not c.title.endswith("章第"))
        ]
        n_cases = sum(len(c.case_starts) for c in chapters)
        # 行归属率：按构造应为 100%（首章前/章间/末尾的行都由区间扩展承接）；
        # n_lines 为 0 时（空输入）视为全覆盖。
        covered = 0
        for c in chapters:
            covered += c.end_line - c.start_line + 1
        coverage = (covered / n_lines) if n_lines else 1.0
        return StructureReport(
            n_chapters=len(chapters),
            numbering_gaps=gaps,
            numbering_dups=dups,
            variants=variants,
            cross_refs=cross_refs,
            n_cases=n_cases,
            line_coverage=coverage,
        )
