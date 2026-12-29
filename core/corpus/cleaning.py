"""古籍清洗器：原文 → 干净正文（阶段1 · 任务#1）。

为什么清洗必须排在管道最前（先清后切）：
- embedding 不挑食：脏文本一旦入库就变成"向量化的垃圾"，检索"求财"时
  HYPERLINK 残留可能莫名排进 top-5，且事后无法从向量空间里挑出来；
- 清洗是全链路唯一可逆的阶段：删错了对照原文还能改回，所以所有删除
  必须记原文件行号（removed_lines），报告供人工抽查（误伤率抽样）。

误伤控制三件套（本模块的设计核心）：
1. 白名单思维：本模块没有任何"按字符类别清除未知字符"的规则——爻符
   ′ ″ O X 看似乱码实为语义核心（′=少阳 ″=少阴 O=老阳 X=老阴；另有
   点写法：、、 阴爻 / 、． 阴爻 / ．． 阴爻 / 单 、 阳爻），一个
   "删非常用字符"的规则就能毁掉整本书的卦象信息；
2. 成组保护：全角点 ． 有双重身份——孤立夹在汉字间是句号误用（该修，
   实测 18 处），与顿号/点相邻是阴爻爻符（该留，实测 3 处），用正则
   前后看（lookaround）区分，不做全局替换；
3. 宁漏勿错：块删除（录入者言/目录）找不到结束锚点就不删、只进存疑
   清单；存疑字（第又十五 / 卦象行"辰士"）只进报告不动文，留人工裁决。

规则即管道：RULES 是有序规则列表，删除类 → 归一化类 → 修复类 →
存疑收集 → 空行收敛；每条规则可独立单测，加规则 = 追加列表项。
所有规则统一签名 list[Line] -> list[Line]（行规则用 _line_rule 提升），
这样"原文件 1-based 行号"能一路携带到报告里做审计。

规则顺序与锚点的关系（易踩坑）：目录行带 Word 换页符 \x0c 前缀
（如 "\x0c目    录"），卷一锚点行也是——所以 strip_control_chars 必须
排在块锚点匹配之前，否则目录块的"删到下一卷为止"会一路误删到卷二。
"""
import re
from collections.abc import Callable
from dataclasses import dataclass, field

# 原文件行号 + 当前行文本。行号永不变化，是审计的锚。
Line = tuple[int, str]

# 规则签名：整体变换行列表，同时向 report 记账。
RuleFn = Callable[["list[Line]", "CleaningReport"], "list[Line]"]


@dataclass
class CleaningReport:
    """清洗审计报告：能回答"删了什么/各多少/在哪几行/存疑哪些"。"""

    removed_lines: list[int] = field(default_factory=list)  # 被删的原文行号
    rule_stats: dict[str, int] = field(default_factory=dict)  # 每条规则触发次数
    suspicious: list[tuple[int, str]] = field(default_factory=list)  # (行号, 说明) 存疑不动文


@dataclass
class CleanResult:
    text: str
    report: CleaningReport


# ---------------------------------------------------------------- 锚点与模式
# 全部经过全量语料验证（2026-12-26，scripts/clean_corpus.py 报告里复核）。

_TRANSCRIBER_START = re.compile(r"^录入者言\s*$")  # 转录者留言段起点
_TOC_START = re.compile(r"^\s*目\s+录\s*$")  # 目录页起点（"目    录"，含 \x0c 前缀的行先由规则0清掉）

# 卷首署名/书名页（整行匹配，正文长句不会命中；覆盖实测全部变体：
# 野  鹤  老  人  著 / [宋]野鹤老人 著 / 野鹤老人著，楚江李坦我鉴定（卷四合并行）
# / 婿阵之吉茂生男茹芝山秀（卷四断行）等）
_BOILERPLATE_PATTERNS = [
    re.compile(r"^增\s+删\s+卜\s+易\s*$"),  # 书名页（带空格；不匹配"增删卜易卷之N"）
    re.compile(r"^(\[宋\]\s*)?野\s*鹤\s*老\s*人\s*著\s*([，,]\s*楚江李坦我平?\s*鉴定)?\s*$"),
    re.compile(r"^楚江李.*鉴\s*定\s*$"),
    re.compile(r"^湖南李文辉.*$"),
    re.compile(r"^婿.*茹芝山秀\s*$"),
]

# Word 域残留：HYPERLINK 链接行、PAGE 页码行
_HYPERLINK_MARK = "HYPERLINK"
_PAGE_MARK = re.compile(r"^PAGE\s*\d*\s*$")

# 孤立全角点 → 句号。前后看排除爻符写法（、、 、． ．．）：与顿号/点
# 相邻的 ． 是"两点为拆"的阴爻，孤立的 ． 是句号误用。
_LONE_DOT = re.compile(r"(?<![、．])．(?![、．])")

# 确定的录错字修复（上下文无歧义才进这张表；存疑的走 suspicious）
_TYPO_FIXES = [
    (re.compile("画乍"), "画作"),  # "画乍'′'为少阳"，同段下文即作"画作"
    (re.compile("称阼"), "称作"),  # "称阼'重'"，上文即作"称作"
    (re.compile("^坤官八卦"), "坤宫八卦"),  # 八宫表头，其余七宫均作"宫"；锚定行首防正文误伤
    (re.compile("第十—"), "第十一"),  # 破折号误录（实测仅目录 2 处，目录删除后为防御规则）
    # ↓ 以下 2026-12-26 用户裁决确认（原存疑清单升级，证据见 docs/问题记录.md 与清洗报告）：
    (re.compile(r"(?<=[辰丑戌未午巳卯子亥寅申])士"), "土"),  # 卦象行五行标注，8 处：同行自证（1 错 N 对）/全书写法一致
    # 注意："第又十五"曾误判为错字并修复——后经原书目录全量核实，"第又N"是原书
    # 自身的编号体例（同号复用：十五/又十五、二十六/又二十六×3、五十五/又五十五、
    # 八十二/又八十二），该修复已撤销（docs/问题记录.md P-004），"又"字必须原样保留。
]

# 存疑清单：大概率是错但不敢自动改，只报告，留人工对照原书裁决
# （2026-12-26 用户已裁决确认"士→土"移入 _TYPO_FIXES；"第又十五"经核实为
#  原书编号体例而非错字（P-004），原样保留。此表留给今后新发现的存疑模式）
_SUSPICIOUS_PATTERNS: list[tuple[re.Pattern, str]] = []


# ---------------------------------------------------------------- 行规则工具


def _line_rule(name: str, fn: Callable[[str], "str | None"]) -> RuleFn:
    """把"单行 → 新行 / None(删除)"的函数提升为整表规则，并记账。

    删除行规则（返回 None）：记 removed_lines + 触发数 = 删除行数；
    变换行规则：内容变化才计一次。
    """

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


# ---------------------------------------------------------------- 各条规则


def _strip_control_chars(lines: list[Line], report: CleaningReport) -> list[Line]:
    """规则0：删 Word 换页符 \x0c 等控制字符（保留 \n）。

    必须最先跑：目录/卷锚点行带着 \x0c 前缀（"\x0c目    录"），
    不先清掉，块规则的锚点匹配就会错位甚至误删到下一卷。
    统计口径：删除的控制字符总数（实测 5 个 \x0c）。
    """

    def fn(text: str) -> str:
        new = re.sub(r"[\x0c\x0b\r]", "", text)
        if new != text:
            report.rule_stats["strip_control_chars"] = report.rule_stats.get("strip_control_chars", 0) + 1
        return new

    out = []
    for no, text in lines:
        out.append((no, fn(text)))
    return out


def _remove_hyperlink(lines: list[Line], report: CleaningReport) -> list[Line]:
    """删除含 HYPERLINK 域的整行（实测 2 行：转录者邮箱行 / 书尾广告行，均非正文）。"""
    return _line_rule(
        "remove_hyperlink",
        lambda t: None if _HYPERLINK_MARK in t else t,
    )(lines, report)


def _remove_transcriber_block(lines: list[Line], report: CleaningReport) -> list[Line]:
    """删除"录入者言"整段（转录者的个人说明，非原书内容）。

    块范围 = 起点行 → 目录锚点（或卷锚点，谁先出现）。结束锚点找不到
    就不删、只上报——宁漏勿错。
    """
    start = next((i for i, (_, t) in enumerate(lines) if _TRANSCRIBER_START.match(t.strip())), None)
    if start is None:
        return lines
    end = next(
        (i for i in range(start + 1, len(lines)) if _TOC_START.match(lines[i][1].strip()) or _is_content_anchor(lines[i][1])),
        None,
    )
    if end is None:
        report.suspicious.append((lines[start][0], "发现'录入者言'但找不到结束锚点，未删除"))
        return lines
    removed = lines[start:end]
    report.removed_lines.extend(no for no, _ in removed)
    report.rule_stats["remove_transcriber_block"] = len(removed)
    return lines[:start] + lines[end:]


def _remove_toc_block(lines: list[Line], report: CleaningReport) -> list[Line]:
    """删除目录页（章名+点线+页码，实测 137 条点线行）。

    章名信息正文里都有，目录只是排版产物，入库会重复污染向量空间；
    块范围 = 目录锚点 → 第一个卷锚点（"增删卜易卷之N"，正文起点）。
    结束锚点找不到就不删、只上报。
    """
    start = next((i for i, (_, t) in enumerate(lines) if _TOC_START.match(t.strip())), None)
    if start is None:
        return lines
    end = next((i for i in range(start + 1, len(lines)) if _is_content_anchor(lines[i][1])), None)
    if end is None:
        report.suspicious.append((lines[start][0], "发现目录但找不到卷锚点，未删除"))
        return lines
    removed = lines[start:end]
    report.removed_lines.extend(no for no, _ in removed)
    report.rule_stats["remove_toc_block"] = len(removed)
    return lines[:start] + lines[end:]


def _is_content_anchor(text: str) -> bool:
    """正文起点锚点："增删卜易卷之一/二/三/四（终）"。卷四终的收尾行也是锚点。"""
    return text.strip().startswith("增删卜易卷之")


def _remove_boilerplate(lines: list[Line], report: CleaningReport) -> list[Line]:
    """删除书名页与卷首署名行（野鹤老人著/鉴定/校阅人名单），每卷卷首都有。

    整行锚定匹配——正文里提到"野鹤老人"的句子是长句，不会整行只有署名。
    """
    def fn(text: str) -> "str | None":
        stripped = text.strip()
        return None if any(p.match(stripped) for p in _BOILERPLATE_PATTERNS) else text

    return _line_rule("remove_boilerplate", fn)(lines, report)


def _remove_page_marks(lines: list[Line], report: CleaningReport) -> list[Line]:
    """删除 Word 页码域残留行（实测书尾 2 行：'PAGE' / 'PAGE  142'）。"""
    return _line_rule(
        "remove_page_marks",
        lambda t: None if _PAGE_MARK.match(t.strip()) else t,
    )(lines, report)


def _normalize_whitespace(lines: list[Line], report: CleaningReport) -> list[Line]:
    """空白归一化：行首尾 strip，行内 tab/全角空格/连续空格压成单个半角空格。

    Word 表格排版残留（实测 610 个 tab）会让卦象行充满空列，
    归一化后"父母未土″世 妻财寅木″"更利于 embedding。
    """

    def fn(text: str) -> str:
        return re.sub(r"[ \t\u3000]+", " ", text).strip()

    return _line_rule("normalize_whitespace", fn)(lines, report)


def _normalize_punct(lines: list[Line], report: CleaningReport) -> list[Line]:
    """孤立全角点 → 句号（18 处句号误用）；与顿号/点相邻的 ． 是阴爻爻符，保护。"""

    def fn(text: str) -> str:
        new, n = _LONE_DOT.subn("。", text)
        if n:
            report.rule_stats["normalize_punct"] = report.rule_stats.get("normalize_punct", 0) + n
        return new

    return [(no, fn(t)) for no, t in lines]


def _fix_typos(lines: list[Line], report: CleaningReport) -> list[Line]:
    """确定录错字修复：替换次数进统计，报告可对账。"""

    def fn(text: str) -> str:
        total = 0
        for pattern, repl in _TYPO_FIXES:
            text, n = pattern.subn(repl, text)
            total += n
        if total:
            report.rule_stats["fix_typos"] = report.rule_stats.get("fix_typos", 0) + total
        return text

    return [(no, fn(t)) for no, t in lines]


def _collect_suspicious(lines: list[Line], report: CleaningReport) -> list[Line]:
    """存疑字只报告不改文（宁漏勿错）：匹配处带 ±12 字上下文，方便人工对照。"""
    for no, text in lines:
        for pattern, why in _SUSPICIOUS_PATTERNS:
            for m in pattern.finditer(text):
                ctx = text[max(0, m.start() - 12) : m.end() + 12]
                report.suspicious.append((no, f"'{m.group()}' @ …{ctx}…：{why}"))
                report.rule_stats["collect_suspicious"] = report.rule_stats.get("collect_suspicious", 0) + 1
    return lines


def _collapse_blank_runs(lines: list[Line], report: CleaningReport) -> list[Line]:
    """连续空行收敛为单行（保留段落分隔信号），并裁掉首尾空行。统计口径：删除的空行数。"""
    out: list[Line] = []
    prev_blank = False
    for no, text in lines:
        if text.strip() == "":
            if prev_blank:
                report.removed_lines.append(no)
                report.rule_stats["collapse_blank_runs"] = report.rule_stats.get("collapse_blank_runs", 0) + 1
                continue
            out.append((no, ""))
            prev_blank = True
        else:
            out.append((no, text))
            prev_blank = False
    # 首尾裁剪（此时首尾若为空白行，都是 Word 排版残留）
    while out and out[0][1].strip() == "":
        report.removed_lines.append(out.pop(0)[0])
        report.rule_stats["collapse_blank_runs"] = report.rule_stats.get("collapse_blank_runs", 0) + 1
    while out and out[-1][1].strip() == "":
        report.removed_lines.append(out.pop()[0])
        report.rule_stats["collapse_blank_runs"] = report.rule_stats.get("collapse_blank_runs", 0) + 1
    return out


# ---------------------------------------------------------------- Cleaner


class Cleaner:
    """清洗器：clean(原文) -> CleanResult(text=清洗后文本, report=审计报告)。"""

    # 有序规则表：删除类 → 归一化类 → 修复类 → 存疑收集 → 空行收敛。
    # 顺序即语义：控制字符最先（锚点依赖它），空行收敛最后（前面规则会删出行来）。
    _RULES: list[tuple[str, RuleFn]] = [
        ("strip_control_chars", _strip_control_chars),
        ("remove_hyperlink", _remove_hyperlink),
        ("remove_transcriber_block", _remove_transcriber_block),
        ("remove_toc_block", _remove_toc_block),
        ("remove_boilerplate", _remove_boilerplate),
        ("remove_page_marks", _remove_page_marks),
        ("normalize_whitespace", _normalize_whitespace),
        ("normalize_punct", _normalize_punct),
        ("fix_typos", _fix_typos),
        ("collect_suspicious", _collect_suspicious),
        ("collapse_blank_runs", _collapse_blank_runs),
    ]

    def clean(self, text: str) -> CleanResult:
        report = CleaningReport()
        # split("\n") 而非 splitlines()：保证行号与文件行号一致（splitlines 会被 \x0c 额外分行）
        lines: list[Line] = [(i, t) for i, t in enumerate(text.split("\n"), start=1)]
        for _, rule in self._RULES:
            lines = rule(lines, report)
        report.removed_lines.sort()
        report.suspicious.sort()
        return CleanResult(text="\n".join(t for _, t in lines) + ("\n" if lines else ""), report=report)
