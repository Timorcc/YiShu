"""分片器：清洗后正文 → 三种策略的 CorpusChunk（阶段1 · 任务#4）。

设计文档：docs/模块设计/04-分片chunking.md（侦察三约束：行是天然单元 /
bge 512 token 上限 → 500 字压顶 / 章大小极不均需二级切分）。

核心原则——所有策略只在**行边界**切分，永不切断一行：
一排卦象（"父母未土″世 妻财寅木″"）从中间截开是语义灾难，而清洗后的
"行"天然就是语义单元（一句话或一排卦象）。这是数据侦察驱动的决定：
清洗把连续空行收敛后全书只剩 9 个"空行段落"（最大 36919 字），段落
作为切换单元等于按卷切，不可用。

三种策略是评估矩阵的自变量（同输入同输出，可互换）：
- FIXED    滑窗基线，无视结构。切断卦例是预期行为——它是对照组，
           它的"切断统计"就是架构文档关键洞察（fixed 必切断卦例）的直接证据；
- SEMANTIC 相邻行 embedding 相似度找话题转换低谷，段合并到上限；
- CHAPTER  章边界 + 卦例边界（主力策略，假设预验指标"卦例完整率"）。

bge-small-zh-v1.5 的 512 token 上限是硬物理约束：超限内容被模型静默
截断（尾部根本不进向量），所以全部分片 ≤ 500 字（≈475 token 余量）。
"""
import re
from dataclasses import dataclass
from typing import Protocol

from core.corpus.models import ChunkStrategy, CorpusChunk, School, SectionRef

# ---------------------------------------------------------------- 公共参数

MAX_CHARS = 500  # 分片上限：bge 512 token 截断线（中文≈1字1token，留余量）
MIN_CHARS = 100  # 碎尾合并线：太小的碎片语义撑不起一个向量

# FIXED 滑窗参数
FIXED_TARGET = 400  # 目标长度（达到后在行边界闭合）
FIXED_OVERLAP = 60  # 重叠：跨窗保留指代上下文（断文引用前文卦象）

# SEMANTIC 断点分位（相似度序列的 P25 分位以下视为话题转换点）
SEMANTIC_PERCENTILE = 25

# 卦象行模式：六亲(兄弟/子孙/官鬼/妻财/父母)+地支+五行
_HEXAGRAM_LINE = re.compile(r"(兄弟|子孙|官鬼|妻财|父母)[子丑寅卯辰巳午未申酉戌亥][水木火土金]")

# 批注标记（编者李我平的点评，区别于野鹤原文）
_ANNOTATION_MARK = "李我平曰"

# 章标题 → 事类标签的编号剥离
_TITLE_NO = re.compile(r"第?[一二三四五六七八九十百零又]+$")


@dataclass
class ChapterInfo:
    """structure.json 里一章的解包（chunker 只吃这个，不碰原始 dict 结构）。"""

    order: int
    title: str
    display_no: str
    juan: str
    start_line: int  # 1-based，对齐 clean.txt
    end_line: int
    case_starts: list[int]


def load_chapters(tree: dict) -> list[ChapterInfo]:
    """structure.json → 扁平章列表（#2 产出的行号契约在这里消费）。"""
    out: list[ChapterInfo] = []
    for vol in tree["volumes"]:
        for c in vol["chapters"]:
            out.append(
                ChapterInfo(
                    order=c["order"],
                    title=c["title"],
                    display_no=c["display_no"],
                    juan=vol["juan"],
                    start_line=c["start_line"],
                    end_line=c["end_line"],
                    case_starts=list(c["case_starts"]),
                )
            )
    out.sort(key=lambda c: c.start_line)
    return out


# ---------------------------------------------------------------- 协议


class Chunker(Protocol):
    """分片器接口：三策略同构（评估矩阵"换策略重跑"= 换 build_chunker 参数）。"""

    strategy: ChunkStrategy

    def chunk(self, lines: list[str], chapters: list[ChapterInfo]) -> list[CorpusChunk]: ...


# ---------------------------------------------------------------- 公共工具


def _category_of(title: str) -> str | None:
    """章标题 → 事类标签。先剥行尾编号、再剥章尾字。

    "求财章第八十二"→求财；"四时旺相章第又十五"→四时旺相；
    "鬼神章一百二"→鬼神；"卦象图第二"→卦象图（图类保留"图"字）。
    顺序必须先剥编号：否则"…一百二"不以章字结尾，第一步会漏剥。
    """
    body = _TITLE_NO.sub("", title)
    if body.endswith("章"):
        body = body[:-1]
    return body or None


def _join_text(lines: list[str]) -> str:
    """与 _make_chunk 完全一致的文本拼接（滤空行、\n 连接）。

    长度判断必须用同一口径："".join（不含换行）会低估长度，
    495 字的章 + 换行符就悄悄滑进 bge 截断区。
    """
    return "\n".join(t for t in lines if t.strip())


def _make_chunk(
    *,
    order: int,
    seq: int,
    lines: list[str],
    line_span: tuple[int, int],
    ch: ChapterInfo,
    strategy: ChunkStrategy,
) -> CorpusChunk:
    """行段 → CorpusChunk。

    chunk_id 用章 order 而非编号——"又十五"两章编号相同会撞 id；id 定稿后不变。
    行级打标：
    - is_case：**本分片行跨度内**含卦例起点行，或全由卦象行构成
      （注意必须是分片自身区间——检查章区间会把纯方法论片错标成卦例）；
    - is_annotation：以"李我平曰"批注行为主的行段；
    - category：章标题剥编号即事类。
    """
    text_lines = [t for t in lines if t.strip()]
    text = "\n".join(text_lines)
    span_start, span_end = line_span
    case_in_range = any(span_start <= ln <= span_end for ln in ch.case_starts) if ch.case_starts else False
    hex_ratio = sum(1 for t in text_lines if _HEXAGRAM_LINE.search(t)) / max(1, len(text_lines))
    return CorpusChunk(
        chunk_id=f"zengshanbuyi-{order:03d}-{seq:02d}",
        text=text,
        school=School.LIUYAO,  # 《增删卜易》通书皆六爻
        strategy=strategy,
        section=SectionRef(
            book="增删卜易",
            juan=ch.juan,
            chapter=ch.title,
            para_no=seq,
        ),
        category=_category_of(ch.title),
        is_case=case_in_range or hex_ratio >= 0.5,
        is_annotation=sum(1 for t in text_lines if _ANNOTATION_MARK in t) > len(text_lines) / 2,
        token_len=len(text),
        line_span=line_span,
    )


def _merge_small(chunks: list[CorpusChunk]) -> list[CorpusChunk]:
    """碎尾合并：尾部 <MIN_CHARS 的 chunk 并入前一个（同章内）。"""
    if len(chunks) <= 1:
        return chunks
    out = [chunks[0]]
    for cur in chunks[1:]:
        prev = out[-1]
        if (
            prev.section.chapter == cur.section.chapter
            and len(cur.text) < MIN_CHARS
            and len(prev.text) + len(cur.text) + 1 <= MAX_CHARS
        ):
            prev.text = prev.text + "\n" + cur.text
            prev.token_len = len(prev.text)
            prev.is_case = prev.is_case or cur.is_case
            prev.is_annotation = prev.is_annotation or cur.is_annotation
            # 行跨度延伸（同章内顺序合并）：追溯锚保持连续
            if prev.line_span and cur.line_span:
                prev.line_span = (prev.line_span[0], cur.line_span[1])
        else:
            out.append(cur)
    return out


def _chapter_of_line(lineno: int, chapters: list[ChapterInfo]) -> ChapterInfo | None:
    for ch in chapters:
        if ch.start_line <= lineno <= ch.end_line:
            return ch
    return None


# ---------------------------------------------------------------- FIXED


class FixedChunker:
    """滑窗基线：target 400 字贪心累积，行边界闭合，60 字重叠。

    完全无视章/卦例边界——对照组的本分。切断卦例的统计是实验证据。
    跨章窗口按起始行归属章（SectionRef 如实记录，宁可粗也不撒谎）。
    """

    strategy = ChunkStrategy.FIXED

    def chunk(self, lines: list[str], chapters: list[ChapterInfo]) -> list[CorpusChunk]:
        by_pos = sorted(chapters, key=lambda c: c.start_line)
        out: list[CorpusChunk] = []
        seq_by_order: dict[int, int] = {}
        i, n = 0, len(lines)
        while i < n:
            if not lines[i].strip():
                i += 1  # 空行不作窗口起点（窗内的空行保留为段落分隔）；
                continue  # 防尾部空行独占一窗 → text="" 违反契约
            start = i
            acc = 0
            while i < n and (acc < FIXED_TARGET or i == start):
                # 硬顶：放不下就不加（防最后一行把窗口顶过 500 → bge 截断区）
                if i > start and acc + len(lines[i]) + 1 > MAX_CHARS:
                    break
                acc += len(lines[i]) + 1
                i += 1
            ch = _chapter_of_line(start + 1, by_pos)
            if ch is None:  # 结构外行（#2 保证不存在；防御性前进）
                continue
            seq = seq_by_order.get(ch.order, 0) + 1
            seq_by_order[ch.order] = seq
            out.append(
                _make_chunk(
                    order=ch.order,
                    seq=seq,
                    lines=lines[start:i],
                    line_span=(start + 1, i),
                    ch=ch,
                    strategy=self.strategy,
                )
            )
            # 重叠：从窗尾回退累计 ≥OVERLAP 字
            back, j = 0, i - 1
            while j > start and back < FIXED_OVERLAP:
                back += len(lines[j]) + 1
                j -= 1
            i = j + 1
        return out


# ---------------------------------------------------------------- SEMANTIC


class SemanticChunker:
    """相邻行 embedding 相似度断点：话题转换低谷处切，段合并到上限。

    原理：每行单独 embedding，相邻向量余弦相似度低 = 话题漂移点；
    断点阈值 = 相似度序列的 P25 分位（参数化）。段间贪心合并到 ≤500 字。
    embedder 构造注入（Embedder 协议）——测试塞假向量，全量跑用本地 bge。
    """

    strategy = ChunkStrategy.SEMANTIC

    def __init__(self, embedder, percentile: int = SEMANTIC_PERCENTILE) -> None:
        self._embedder = embedder
        self._percentile = percentile

    def chunk(self, lines: list[str], chapters: list[ChapterInfo]) -> list[CorpusChunk]:
        by_pos = sorted(chapters, key=lambda c: c.start_line)
        idx_lines = [(i, t) for i, t in enumerate(lines) if t.strip()]
        if not idx_lines:
            return []
        vecs = self._embedder.embed([t for _, t in idx_lines])
        # 归一化向量的点积 = 余弦相似度（LocalEmbedder 已归一化）
        sims = [sum(a * b for a, b in zip(vecs[k], vecs[k + 1])) for k in range(len(vecs) - 1)]
        threshold = self._threshold(sims)
        # 断点 → 段（idx_lines 下标半开区间）
        segments: list[tuple[int, int]] = []
        seg_start = 0
        for k, s in enumerate(sims):
            if s < threshold:
                segments.append((seg_start, k + 1))
                seg_start = k + 1
        segments.append((seg_start, len(idx_lines)))
        # 段合并贪心到 MAX_CHARS
        merged: list[list[int]] = []
        cur_idx: list[int] = []
        cur_len = 0
        for a, b in segments:
            seg_len = sum(len(idx_lines[k][1]) + 1 for k in range(a, b))
            if cur_idx and cur_len + seg_len > MAX_CHARS:
                merged.append(cur_idx)
                cur_idx, cur_len = [], 0
            cur_idx.extend(range(a, b))
            cur_len += seg_len
        if cur_idx:
            merged.append(cur_idx)
        # 段 → chunk（按起始行归属章）；超限组用 _cut_lines 硬顶二次切
        out: list[CorpusChunk] = []
        seq_by_order: dict[int, int] = {}
        for group in merged:
            group_lines = [lines[k] for k in group]
            if len(_join_text(group_lines)) <= MAX_CHARS:
                spans = [group]
            else:
                # 硬顶：超限组行边界二次切（话题段作为原子会放行超长段 → bge 截断区）
                spans = []
                pos = 0
                for piece in _cut_lines(group_lines, MAX_CHARS):
                    spans.append(group[pos : pos + len(piece)])
                    pos += len(piece)
            for span in spans:
                ch = _chapter_of_line(span[0] + 1, by_pos)
                if ch is None:
                    continue
                seq = seq_by_order.get(ch.order, 0) + 1
                seq_by_order[ch.order] = seq
                out.append(
                    _make_chunk(
                        order=ch.order,
                        seq=seq,
                        lines=[lines[k] for k in span],
                        line_span=(span[0] + 1, span[-1] + 1),
                        ch=ch,
                        strategy=self.strategy,
                    )
                )
        return out

    def _threshold(self, sims: list[float]) -> float:
        if not sims:
            return 0.0
        ordered = sorted(sims)
        k = max(0, min(len(ordered) - 1, len(ordered) * self._percentile // 100))
        return ordered[k]


# ---------------------------------------------------------------- CHAPTER


class ChapterChunker:
    """章节感知主力策略：小章整片；大章优先在卦例边界二级切。

    1. 章 ≤ MAX_CHARS：整章一片（中位 388 字，多数直接整片）；
    2. 大章：卦例起点把章切成 [方法论]/[卦例] 交替段——卦例段（卦象排+
       断文）优先聚一片；方法论段行边界贪心切；
    3. 段仍超限：二次行切（_cut_lines 保护卦象排头部 6 行不被切开头）；
    4. 碎尾并前片（_merge_small）。
    """

    strategy = ChunkStrategy.CHAPTER

    def chunk(self, lines: list[str], chapters: list[ChapterInfo]) -> list[CorpusChunk]:
        out: list[CorpusChunk] = []
        for ch in sorted(chapters, key=lambda c: c.start_line):
            body = lines[ch.start_line - 1 : ch.end_line]
            if len(_join_text(body)) <= MAX_CHARS:
                out.append(
                    _make_chunk(
                        order=ch.order,
                        seq=1,
                        lines=body,
                        line_span=(ch.start_line, ch.end_line),
                        ch=ch,
                        strategy=self.strategy,
                    )
                )
                continue
            # 大章：卦例起点切交替段，逐段产出
            chapter_chunks: list[CorpusChunk] = []
            seq = 0
            for a, b in self._segments_of(ch, len(body)):
                seg_lines = body[a:b]
                seg_span = (ch.start_line + a, ch.start_line + b - 1)
                if len(_join_text(seg_lines)) <= MAX_CHARS:
                    seq += 1
                    chapter_chunks.append(
                        _make_chunk(
                            order=ch.order, seq=seq, lines=seg_lines, line_span=seg_span, ch=ch, strategy=self.strategy
                        )
                    )
                else:
                    # 段仍超限：行边界贪心二次切（_cut_lines 保护卦象排头部）
                    pos = a
                    for piece in _cut_lines(seg_lines, MAX_CHARS):
                        seq += 1
                        chapter_chunks.append(
                            _make_chunk(
                                order=ch.order,
                                seq=seq,
                                lines=piece,
                                line_span=(ch.start_line + pos, ch.start_line + pos + len(piece) - 1),
                                ch=ch,
                                strategy=self.strategy,
                            )
                        )
                        pos += len(piece)
            out.extend(_merge_small(chapter_chunks))
        return out

    def _segments_of(self, ch: ChapterInfo, n_lines: int) -> list[tuple[int, int]]:
        """卦例起点 → [0,s1)[s1,s2)…[sk,end) 交替段（0-based 半开区间）。"""
        starts = [ln - ch.start_line for ln in ch.case_starts if 0 <= ln - ch.start_line < n_lines]
        bounds: list[tuple[int, int]] = []
        prev = 0
        for s in starts:
            if s > prev:
                bounds.append((prev, s))
            prev = s
        if prev < n_lines:
            bounds.append((prev, n_lines))
        return bounds or [(0, n_lines)]


def _cut_lines(seg_lines: list[str], max_chars: int) -> list[list[str]]:
    """行边界贪心切：每片 ≤max_chars。

    卦象排保护：片头若是卦象行，则前 6 行内不设切点（一卦六爻的排 +
    首段断文保在一起——被从中间截开的卦象排对断卦引用是灾难）。
    """
    pieces: list[list[str]] = []
    i, n = 0, len(seg_lines)
    while i < n:
        head_protect = 6 if _HEXAGRAM_LINE.search(seg_lines[i]) else 0
        j = i + 1
        acc = len(seg_lines[i]) + 1
        while j < n and acc < max_chars:
            # 硬顶：放不下就不加（防最后一行把分片顶过上限 → bge 截断区）
            if acc + len(seg_lines[j]) + 1 > max_chars:
                break
            acc += len(seg_lines[j]) + 1
            j += 1
        # 保护：若切点落在保护区（片头卦象排前 6 行内），延到保护区末
        if head_protect and j - i < head_protect and j < n:
            j = i + head_protect
        pieces.append(seg_lines[i:j])
        i = j
    return pieces


# ---------------------------------------------------------------- 工厂


def build_chunker(strategy: ChunkStrategy, embedder=None) -> Chunker:
    """配置 → 构造（与 build_embedder 同款分发模式）。semantic 需 embedder。"""
    if strategy is ChunkStrategy.FIXED:
        return FixedChunker()
    if strategy is ChunkStrategy.CHAPTER:
        return ChapterChunker()
    if strategy is ChunkStrategy.SEMANTIC:
        if embedder is None:
            raise ValueError("SemanticChunker 需要 embedder（构造参数）")
        return SemanticChunker(embedder)
    raise ValueError(f"未知策略: {strategy}")
