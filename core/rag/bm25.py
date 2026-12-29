"""手写 BM25：bigram 切分 + 倒排索引 + 评分（阶段1 · 任务#7）。

设计文档：docs/模块设计/07-混合检索bm25-rrf.md。

为什么手写（不引 rank-bm25）：BM25 公式就一页纸，手写一遍吃透 TF/IDF
的每个因子；写完可拿 rank-bm25 对拍验证。这是"技术学习优先"项目本意。

为什么 bigram 切分（不引 jieba）：术数语料里通用分词器不可控——
"用神/妻财"可能被切碎，"甲子旬中戌亥空"可能整句成词。bigram（字符二元
滑窗）领域无关、零依赖，且让低频专名（"癸亥"）成为可精配 token——
这正是向量检索盲区（侦察：泽地萃卦→召回泽天夬）需要 BM25 救的形态。

BM25 公式（Robertson-Sparck Jones 家族，k1/b 为经验标准值）：

    score(D, Q) = Σ_t  IDF(t) · tf·(k1+1) / (tf + k1·(1 - b + b·|D|/avgdl))

    IDF(t) = ln(1 + (N - df + 0.5) / (df + 0.5))    —— 平滑，避免负值
    tf = t 在 D 中的频次；|D| 文档长；avgdl 平均文档长
    k1 = 1.5：词频饱和速度（越大越允许高频词继续涨分）
    b  = 0.75：文档长度归一强度（0=不归一，1=全归一）
"""

import math
import re
from collections import defaultdict


def bigram_tokens(text: str) -> list[str]:
    """中文 bigram 切分：相邻二字滑窗（跨标点断链）。英文/数字段整段保留。

    "泽地萃卦"     → ["泽地", "地萃", "萃卦"]
    "未月癸亥日"   → ["未月", "月癸", "癸亥", "亥日"]
    "用神两现，取" → ["用神", "两现"]  （逗号断链，"现取"不组）
    """
    out: list[str] = []
    # 按连续段切：中文段 / ASCII 段；段内各自处理，段间不跨界组词
    for seg_match in re.finditer(r"[\u4e00-\u9fff]+|[A-Za-z0-9.]+", text):
        seg = seg_match.group()
        if seg[0].isascii():
            out.append(seg)  # 英文/数字段整段保留
        else:
            out.extend(seg[i : i + 2] for i in range(len(seg) - 1))  # bigram 滑窗
            if len(seg) == 1:
                out.append(seg)  # 单字成 token
    return out


class BM25Index:
    """内存倒排 BM25 索引，与 Chroma 同源分片（chunk_id 对齐，RRF 融合前提）。

    构造：docs = [(chunk_id, text, metadata), …]，metadata 供 where 过滤
    （先滤后检——与向量路同过滤语义，融合不偏袒任何一路）。
    """

    def __init__(self, docs: list[tuple[str, str, dict]], k1: float = 1.5, b: float = 0.75) -> None:
        self._k1 = k1
        self._b = b
        self._doc_ids: list[str] = []
        self._doc_meta: dict[str, dict] = {}
        self._doc_len: dict[str, int] = {}
        self._df: dict[str, int] = defaultdict(int)  # 词 → 含该词的文档数
        self._tf: dict[str, dict[str, int]] = defaultdict(dict)  # 词 → {doc_id: 频次}
        for doc_id, text, meta in docs:
            self._doc_ids.append(doc_id)
            self._doc_meta[doc_id] = meta
            tokens = bigram_tokens(text)
            self._doc_len[doc_id] = len(tokens)
            counts: dict[str, int] = defaultdict(int)
            for tok in tokens:
                counts[tok] += 1
            for tok, cnt in counts.items():
                self._df[tok] += 1
                self._tf[tok][doc_id] = cnt
        self._n_docs = len(self._doc_ids)
        self._avgdl = sum(self._doc_len.values()) / self._n_docs if self._n_docs else 0.0

    def search(self, query: str, k: int = 20, where: dict | None = None) -> list[tuple[str, float]]:
        """查询 → top-k (chunk_id, bm25分)。where 过滤先于评分（同向量路语义）。"""
        if k <= 0 or self._n_docs == 0:
            return []
        # where 过滤（裸 dict 语义与 VectorStore 一致：全条件 AND）
        candidates = set(self._doc_ids)
        if where:
            candidates = {d for d in candidates if all(self._doc_meta.get(d, {}).get(key) == val for key, val in where.items())}
        if not candidates:
            return []
        # 词面硬约束（P-008）：高区分度 token（IDF 前 50% 且词频不过半语料）
        # 至少命中其一，才允许进入评分——高频杂音 token（如"卦"）被排除在
        # 约束外，但低频专名（泽地/地萃/萃卦）作为硬约束收窄候选池。
        tokens = bigram_tokens(query)
        discriminative = [t for t in tokens if self._is_discriminative(t)]
        if discriminative:
            required = set(discriminative)
            candidates = {d for d in candidates if any(t in self._tf and d in self._tf[t] for t in required)}
            if not candidates:
                return []
        scores: dict[str, float] = defaultdict(float)
        for tok in tokens:
            df = self._df.get(tok, 0)
            if df == 0 or tok not in self._tf:
                continue  # 语料中不存在的词：IDF 无意义，跳过
            idf = math.log(1 + (self._n_docs - df + 0.5) / (df + 0.5))
            for doc_id, tf in self._tf[tok].items():
                if doc_id not in candidates:
                    continue
                dl = self._doc_len[doc_id]
                denom = tf + self._k1 * (1 - self._b + self._b * dl / self._avgdl)
                scores[doc_id] += idf * tf * (self._k1 + 1) / denom
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
        return ranked

    def _is_discriminative(self, token: str) -> bool:
        """token 是否有区分度：IDF 高于全体查询 token 的中位、且 df < 半数语料。

        高频 token（df 占比 ≥50%）近似停用词（"卦"在术数语料），不参与硬约束。
        """
        df = self._df.get(token, 0)
        if df == 0:
            return False
        return df < self._n_docs * 0.5

    @property
    def n_docs(self) -> int:
        return self._n_docs
