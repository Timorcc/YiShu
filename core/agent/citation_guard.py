"""引用校验器：断卦回答的出处与引文两层核对（阶段7 · 幻觉抑制核心）。

设计文档：docs/模块设计/17-MCP与幻觉抑制与调优.md。

红线升级：阶段 3 之前"必须引用原文"只是 prompt 纪律（软约束）——
模型声称引用了，没人核对。本模块补上**事后校验层**（硬数据）：

1. **出处校验**：回答中的"《增删卜易》·卷之N·XX章"是否真实存在——
   对照 structure.json 的 133 章名清单（含"又N"同号体例）；
2. **引文校验**：回答中被「」/“”标记的原文句，是否真实出现在本次
   检索召回的文本里——滑动窗口模糊匹配（容 n 字容差，复述轻微
   改写不算幻觉；硬拦截误伤大——v1 取"标注不拦截"）。

校验结果 GuardReport 进档案 citations_verified 字段 + 前端核验标记。
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# 出处抽取：书名号 + 可选卷 + 章节（章名=非书名号/标点字符，以中文数字收尾）
_CITATION_RE = re.compile(
    r"《增删卜易》(?:[·\s]*卷之[一二三四五六七八九十])?[·\s]*"
    r"(?P<chapter>[^《》\n，。；、“”]{2,30}?第?[一二三四五六七八九十百零又]+)"
    r"(?![一二三四五六七八九十百零又])"  # 数字串后非数字（不吃后续文字）
)
# 引文抽取：中文引号对（“”或「」）内的 ≥6 字文本（太短的引用无校验意义）
_QUOTE_RES = (re.compile(r"“([^”]{6,})”"), re.compile(r"「([^」]{6,})」"), re.compile(r"『([^』]{6,})』"))


@dataclass
class CitationCheck:
    """单条声称引用的核对结果。"""

    claimed: str  # 回答里声称的引用（出处或引文原文）
    kind: str  # "source"（出处）| "quote"（引文）
    verified: bool
    detail: str = ""


@dataclass
class GuardReport:
    """一次断卦回答的核验报告（入档案）。"""

    citations_found: list[CitationCheck] = field(default_factory=list)
    verdict: str = "pass"  # pass：全部真实 | warn：存在校验不过的引用

    @property
    def verified_count(self) -> int:
        return sum(1 for c in self.citations_found if c.verified)

    @property
    def unverified(self) -> list[CitationCheck]:
        return [c for c in self.citations_found if not c.verified]

    def to_json(self) -> dict:
        return {
            "verdict": self.verdict,
            "n_found": len(self.citations_found),
            "n_verified": self.verified_count,
            "checks": [{"claimed": c.claimed[:60], "kind": c.kind, "verified": c.verified, "detail": c.detail[:80]} for c in self.citations_found],
        }


class CitationGuard:
    """两层校验：章名清单（structure.json）+ 召回文本引文匹配。"""

    def __init__(self, chapter_titles: list[str]) -> None:
        # 归一化章名集合：去空白（原书章名本身无空白，模型复述可能加）
        self._chapters = {re.sub(r"\s+", "", t) for t in chapter_titles}

    @classmethod
    def from_structure_json(cls, path: str | Path = "docs/corpus/增删卜易.structure.json") -> "CitationGuard":
        tree = json.loads(Path(path).read_text(encoding="utf-8"))
        titles = [c["title"] for v in tree["volumes"] for c in v["chapters"]]
        return cls(titles)

    # ------------------------------------------------------------ 校验入口

    def verify(self, answer: str, retrieved_texts: list[str]) -> GuardReport:
        """answer：断卦回答全文；retrieved_texts：本次召回的原文片段列表。"""
        report = GuardReport()
        for check in self._check_sources(answer):
            report.citations_found.append(check)
        for check in self._check_quotes(answer, retrieved_texts):
            report.citations_found.append(check)
        report.verdict = "warn" if report.unverified else "pass"
        return report

    # ------------------------------------------------------------ 出处校验

    def _check_sources(self, answer: str) -> list[CitationCheck]:
        checks: list[CitationCheck] = []
        for m in _CITATION_RE.finditer(answer):
            claimed_chapter = m.group("chapter").strip()
            norm = re.sub(r"\s+", "", claimed_chapter)
            # 复述容错：精确 → 补"章" → 去"章"（模型可能省/添章字）
            hit = norm in self._chapters or (norm + "章") in self._chapters or norm.replace("章", "") in self._chapters
            full_claimed = m.group(0)
            checks.append(
                CitationCheck(
                    claimed=full_claimed[:50],
                    kind="source",
                    verified=hit,
                    detail="" if hit else f"章名清单中无：{claimed_chapter!r}",
                )
            )
        return checks

    # ------------------------------------------------------------ 引文校验

    def _check_quotes(self, answer: str, retrieved_texts: list[str]) -> list[CitationCheck]:
        haystack = re.sub(r"\s+", "", "".join(retrieved_texts))  # 召回文本连接（去空白）
        checks: list[CitationCheck] = []
        for pattern in _QUOTE_RES:
            for m in pattern.finditer(answer):
                quote = m.group(1)
                found = self._fuzzy_contains(quote, haystack)
                checks.append(
                    CitationCheck(
                        claimed=quote[:50],
                        kind="quote",
                        verified=found,
                        detail="" if found else "引文未出现在本次召回的原文中",
                    )
                )
        return checks

    @staticmethod
    def _fuzzy_contains(quote: str, haystack: str, tolerance: int = 2) -> bool:
        """模糊包含：quote 是否"大体出现在"haystack（近似编辑距离 ≤ tolerance）。

        模型复述原文会有微小改动（增删 1-2 字/标点）——等长子串比较
        无法对齐这种改动（如"公私皆称意"6 字 vs 原文"公私称意"5 字）。
        方案：滑动起点 + 双指针近似编辑距离（跳过容差内的增删改），
        O(n·m) 但 quote ≤80、召回文本量小，性能无虞。
        """
        q = re.sub(r"[\s，。、；：！？]", "", quote)[:80]
        h = re.sub(r"[\s，。、；：！？]", "", haystack)
        n, m = len(q), len(h)
        if n == 0 or m < n - tolerance:
            return False
        for start in range(m):
            i, diff = 0, 0
            j = start
            while i < n and j < m and diff <= tolerance:
                if q[i] == h[j]:
                    i += 1
                    j += 1
                else:
                    diff += 1  # 改 / 增（quote 侧跳过）/ 删（haystack 侧跳过）统一记 1
                    if i + 1 < n and q[i + 1] == h[j]:  # quote 多了字 → 跳 quote
                        i += 1
                    elif j + 1 < m and q[i] == h[j + 1]:  # haystack 多了字 → 跳 haystack
                        j += 1
                    else:
                        i += 1
                        j += 1
            if i >= n - tolerance and diff <= tolerance:
                return True
        return False
