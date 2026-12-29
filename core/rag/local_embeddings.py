"""本地 embedding：sentence-transformers + BGE 中文检索模型（离线、免费）。

为什么本地：智谱 embedding-3 不在 Coding Plan 套餐内（按量付费），学习期
实验要反复跑，本地模型零成本、不限速、可离线。Embedder Protocol 保证
"换向量器 = 改配置"，评估期想做 本地 vs 云端 对比时随时切回。

原理点备注：
- sentence-transformers 是封装好的流水线：tokenizer 分词 → BERT 编码
  （每个 token 在 12 层 Transformer 里吸收上下文）→ mean pooling 把所有
  token 向量压成 1 个句向量。按项目约定这属于"直接用库"的层——要手写的
  是检索/BM25/RRF，不是 Transformer 本身；
- BGE 中文系是"非对称检索"模型：训练时查询侧统一带指令前缀、文档侧不带，
  推理必须复现同样的输入分布，否则检索质量明显下降 → is_query 参数的由来；
- normalize_embeddings=True 把模长拉成 1：此后 余弦相似度=点积，且与
  L2 距离排序完全等价（Chroma 默认 L2）——三种度量统一，不用再选；
- 首次运行从 HuggingFace 下载模型（约 95MB）；直连慢可设环境变量
  HF_ENDPOINT=https://hf-mirror.com 走镜像，代码不用改。
"""
from collections.abc import Iterator, Sequence


class LocalEmbedder:
    """本地向量器：结构化实现 core.rag.embeddings.Embedder 协议（无需继承）。"""

    # BGE 中文系官方查询指令前缀（训练时的输入分布，推理要复现）
    QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："

    def __init__(
        self,
        model_name: str = "BAAI/bge-small-zh-v1.5",
        *,
        batch_size: int = 64,
        model: object | None = None,
    ) -> None:
        self.model_name = model_name
        self._batch_size = batch_size
        # model：测试注入假模型（与 httpx.MockTransport 同思路，隔离外部依赖）；
        # 真模型懒加载——import 本模块不拖起 torch，首次 embed 才加载（数秒）
        self._model = model

    def embed(self, texts: Sequence[str], *, is_query: bool = False) -> list[list[float]]:
        if not texts:
            return []
        model = self._load_model()
        vectors: list[list[float]] = []
        for batch_no, batch in enumerate(self._iter_batches(texts)):
            # 非对称检索：只有查询侧拼指令前缀，文档侧保持原文
            if is_query:
                batch = [self.QUERY_INSTRUCTION + t for t in batch]
            encoded = model.encode(list(batch), normalize_embeddings=True)
            if len(encoded) != len(batch):
                raise RuntimeError(f"第 {batch_no + 1} 批模型返回 {len(encoded)} 条向量，输入 {len(batch)} 条")
            # 转 python float：模型输出是 numpy 标量，Chroma/JSON 序列化不认
            vectors.extend([list(map(float, vec)) for vec in encoded])
        return vectors

    def _load_model(self) -> object:
        if self._model is None:
            from sentence_transformers import SentenceTransformer  # 懒加载：这里才 import torch 系

            self._model = SentenceTransformer(self.model_name)
        return self._model

    def _iter_batches(self, texts: Sequence[str]) -> Iterator[Sequence[str]]:
        for i in range(0, len(texts), self._batch_size):
            yield texts[i : i + self._batch_size]
