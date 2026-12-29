"""古籍语料管道的数据契约（阶段1核心数据结构）。

设计要点：
- 分片（CorpusChunk）携带完整元数据，检索时可按 派别/章节/事类 过滤；
- 原文 / 卦例 / 批注 分开标记：《增删卜易》 = 原文 + 增删批注 + 大量卦例，
  三类内容检索价值不同，入库时就要区分，事后无法可靠补标。
"""
from enum import Enum

from pydantic import BaseModel, Field, field_validator


class School(str, Enum):
    """术数派别。"""

    LIUYAO = "六爻"
    MEIHUA = "梅花易数"
    DALIUREN = "大六壬"
    XIAOLIUREN = "小六壬"
    QIMEN = "奇门遁甲"
    GENERAL = "通论"  # 跨派别的通用论述


class ChunkStrategy(str, Enum):
    """分片策略（对比实验的自变量）。"""

    FIXED = "fixed"  # 固定长度窗口
    SEMANTIC = "semantic"  # 语义分片（相邻句子相似度断点）
    CHAPTER = "chapter"  # 章节感知（按卷/章/卦例边界切）


class SectionRef(BaseModel):
    """章节定位：一条分片"出身"于哪里，引用出处全靠它。"""

    book: str = Field(description="典籍名，如：增删卜易")
    juan: str | None = Field(default=None, description="卷，如：卷之一")
    chapter: str | None = Field(default=None, description="章/篇标题，如：用神分类")
    section: str | None = Field(default=None, description="小节/专题，如：求财")
    para_no: int | None = Field(default=None, description="小节内段落序号（从 1 开始）")


class CorpusChunk(BaseModel):
    """入库的最小检索单元。"""

    chunk_id: str = Field(description="全局唯一 id：{book}-{chapter}-{para}-{seq} 风格，定稿后不再变")
    text: str = Field(min_length=1, description="分片正文（清洗后）")
    school: School = Field(default=School.GENERAL, description="派别标签")
    strategy: ChunkStrategy = Field(description="产生本分片的分片策略")
    section: SectionRef = Field(description="章节定位（引用出处的依据）")
    category: str | None = Field(default=None, description="事类标签：求财/婚姻/疾病/谋事/官讼/出行…")
    is_case: bool = Field(default=False, description="是否卦例（含卦象+断法的完整案例）")
    is_annotation: bool = Field(default=False, description="是否批注/点评（区别于原文）")
    token_len: int = Field(default=0, description="字符数（中文按字计），入库时统计")
    line_span: tuple[int, int] | None = Field(
        default=None,
        description="原文行跨度 [start, end]（1-based 闭区间）：分片↔原文的审计追溯锚点，"
        "评估'卦例完整率'与出处校验都靠它；None 表示未知（不推荐）",
    )

    @field_validator("chunk_id")
    @classmethod
    def _chunk_id_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("chunk_id 不能为空白")
        return v
