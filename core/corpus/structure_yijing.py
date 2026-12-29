"""易经结构解析器：清洗后正文 → 卦节目录树 + 爻题/传文标记。

设计存档：docs/模块设计/03-章节解析structure.md 附二（2026-12-30）。
核心原则与前两本同源——行号契约、宁漏勿错、行归属率按构造 100%、
异常只报告不强制。

《易经》的结构形态（全量侦察）：
- 节 = 卦（64）+ 序卦传 + 杂卦传（2 块尾部传文），共 66 节；
- 卦内组件不做行级切分（彖曰 62 处行中跟随卦辞），只做**标记**：
  爻题行号、彖曰/象曰/文言曰行号进 Section.case_starts（字段名复用，
  语义="卦内组件标记"——避免数据结构漂移）；
- SectionRef 落到卦级："第一卦 乾 乾为天"。

守恒对账三件套（scripts/parse_structure_yijing.py 硬校验）：
- 64 卦标题零丢失；爻题 386 = 384 爻 + 用九用六；
- 彖曰 64、大象宽主语（君子/先王/王/大人/后 以）64 卦零缺失。
"""

import re
from dataclasses import dataclass, field

# 卦标题：第N卦 卦名 卦象 上下卦（如"第三卦 屯 水雷屯 坎上震下"）
_GUA_TITLE = re.compile(r"^第(?P<no>[一二三四五六七八九十百]+)卦\s+(?P<name>\S+)\s+(?P<xiang>\S+)")
# 尾部传文块标题
_ZHUAN_TITLE = re.compile(r"^(?P<name>序卦传|杂卦传)$")
# 爻题：初九/初六/九二~九五/六二~六五/上九/上六/用九/用六。
# 行首为主，但**行中也有**（实测蒙卦初六被转录并进象曰行：
# "…君子以果行育德。初六：发蒙…"）——不锚定行首，行中同判。
# 文言引文陷阱（乾卦文言实测）：爻题后紧跟"曰"（"初九曰："何谓也？）
# 或行含"何谓也"是文言引用爻辞，不是爻题——L40 OCR 还脱过"曰"
# （"九四：\"或跃在渊\" 何谓也"），靠"何谓也"兜住。
_YAO_TITLE = re.compile(r"(初[九六]|九[二三四五]|六[二三四五]|上[九六]|用[九六])[：:]")
_YAO_IN_WENYAN = re.compile(r"(初[九六]|九[二三四五]|六[二三四五]|上[九六])曰|何谓也")
# 传文标记（行首或行中出现都算——彖曰 62 处行中跟随卦辞）
_ZHUAN_MARK = re.compile(r"(彖曰|象曰|文言曰)")
# 大象宽主语（完整性校验用；侦察陷阱：不止"君子以"——64 卦实测
# 君子54/先王7/王8/大人1/后2/上1（剥卦"上以厚下安宅"））
_DAXIANG = re.compile(r"(君子|先王|王|大人|后|上)以")

_CN_NUM: dict[str, int] = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_to_int(s: str) -> int:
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
    """一节（卦或尾部传）：行号区间 [start_line, end_line] 闭区间，对齐 clean.txt。"""

    order: int
    kind: str  # gua(卦)/xugua(序卦传)/zagua(杂卦传)
    title: str  # 完整标题行（引用出处用它）
    display_no: str  # 卦序号串（"六十三"）
    base_no: int  # 解析数字（63）
    gua_name: str  # 卦名（乾/坤/…；序卦杂卦为块名）
    start_line: int
    end_line: int
    yao_marks: list[int] = field(default_factory=list)  # 爻题行号
    zhuan_marks: list[int] = field(default_factory=list)  # 彖/象/文言行号
    n_yao: int = 0  # 爻题数（6 或 8——乾坤多用九/用六）
    has_tuan: bool = False  # 彖曰在卦内
    has_daxiang: bool = False  # 大象（宽主语口径）在卦内
    has_wenyan: bool = False  # 文言曰在卦内（仅乾坤）


@dataclass
class YijingStructureReport:
    n_sections: int = 0
    n_gua: int = 0
    n_yao_titles: int = 0  # 应为 386
    n_tuan: int = 0  # 应为 64
    n_daxiang: int = 0  # 应为 64（宽主语）
    n_wenyan: int = 0  # 应为 2
    missing_daxiang: list[str] = field(default_factory=list)  # 缺大象卦（宽口径下应空）
    line_coverage: float = 0.0
    odd_gua: list[tuple[str, int]] = field(default_factory=list)  # 爻题数≠6/8 的卦


@dataclass
class YijingStructureResult:
    sections: list[Section]
    report: YijingStructureReport


# ---------------------------------------------------------------- 解析器


class YijingStructureParser:
    """parse(易经 clean 全文) → YijingStructureResult。

    单次线性扫描：卦标题开新节；爻题/传文标记在节内记账；
    文件头的书名行（《易经》）与空行归首卦头（100% 归属）。
    """

    def parse(self, text: str) -> YijingStructureResult:
        lines = text.split("\n")
        sections: list[Section] = []
        current: Section | None = None

        for lineno, raw in enumerate(lines, start=1):
            line = raw.rstrip()
            s = line.strip()
            if not s:
                continue
            m = _GUA_TITLE.match(s)
            if m:
                if current is not None:
                    current.end_line = lineno - 1
                current = Section(
                    order=len(sections),
                    kind="gua",
                    title=s,
                    display_no=m.group("no"),
                    base_no=_cn_to_int(m.group("no")),
                    gua_name=m.group("name"),
                    start_line=lineno,
                    end_line=lineno,  # 占位
                )
                sections.append(current)
                continue
            zm = _ZHUAN_TITLE.match(s)
            if zm:
                if current is not None:
                    current.end_line = lineno - 1
                current = Section(
                    order=len(sections),
                    kind="xugua" if zm.group("name") == "序卦传" else "zagua",
                    title=s,
                    display_no="",
                    base_no=-1,
                    gua_name=zm.group("name"),
                    start_line=lineno,
                    end_line=lineno,
                )
                sections.append(current)
                continue
            if current is None:
                continue  # 文件头书名行（"《易经》"）——归首卦头，见收尾
            # 一行可同时含多种标记（实测蒙 L152："…利贞。彖曰：…
            # 君子以果行育德。初六：发蒙…"——彖+大象+爻题同行），
            # 各自记账不短路；文言引文行（X曰：/何谓也）不计爻题
            if _YAO_TITLE.search(s) and not _YAO_IN_WENYAN.search(s):
                current.yao_marks.append(lineno)
                current.n_yao += 1
            if _ZHUAN_MARK.search(s):
                current.zhuan_marks.append(lineno)
                if "彖曰" in s:
                    current.has_tuan = True
                if "文言曰" in s:
                    current.has_wenyan = True
            if _DAXIANG.search(s):
                current.has_daxiang = True

        # 收尾：末节到文件尾；首卦前的行（书名）归首卦头
        if sections:
            sections[-1].end_line = len(lines)
            if sections[0].start_line > 1:
                sections[0].start_line = 1

        report = self._build_report(sections, len(lines))
        return YijingStructureResult(sections=sections, report=report)

    def _build_report(self, sections: list[Section], n_lines: int) -> YijingStructureReport:
        guas = [s for s in sections if s.kind == "gua"]
        covered = sum(s.end_line - s.start_line + 1 for s in sections)
        return YijingStructureReport(
            n_sections=len(sections),
            n_gua=len(guas),
            n_yao_titles=sum(s.n_yao for s in sections),
            n_tuan=sum(1 for s in guas if s.has_tuan),
            n_daxiang=sum(1 for s in guas if s.has_daxiang),
            n_wenyan=sum(1 for s in guas if s.has_wenyan),
            missing_daxiang=[s.gua_name for s in guas if not s.has_daxiang],
            line_coverage=(covered / n_lines) if n_lines else 1.0,
            # 爻题数合法值：普通卦 6；乾坤 7（六爻+用九/用六）
            odd_gua=[(s.gua_name, s.n_yao) for s in guas if s.n_yao not in (6, 7)],
        )
