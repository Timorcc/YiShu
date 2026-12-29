"""全局配置：从环境变量 / .env 读取（pydantic-settings）。

约定：所有外部服务参数集中在这里，业务代码只依赖 Settings，
不直接读 os.environ —— 方便测试时注入假配置，也避免 key 散落各处。

厂商备注（智谱开放平台，OpenAI 兼容 v4 协议）：
- key 可用环境变量 ZHIPU_API_KEY 或 .env 提供；
- "OpenAI 兼容"是行业事实标准，将来换/加厂商（硅基流动、DeepSeek、本地模型）
  只需改这里的 base_url 与模型名，业务代码不动。
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 模型接入（智谱，OpenAI 兼容协议）
    zhipu_api_key: str = ""
    zhipu_base_url: str = "https://open.bigmodel.cn/api/paas/v4"
    # 硅基流动（OpenAI 兼容 /embeddings，2026-12-29 接入）：embedding 走
    # 它的免费档 BAAI/bge-m3（1024 维对称模型，无需查询前缀）
    siliconflow_api_key: str = ""
    siliconflow_base_url: str = "https://api.siliconflow.cn/v1"
    embedding_model: str = "BAAI/bge-m3"  # 随 provider 走：siliconflow→bge-m3；zhipu→embedding-3
    embedding_dimensions: int | None = None  # embedding-3 默认 2048 维；设为 1024 等可降维省存储；bge-m3 固定 1024 维不支持该参数
    embedding_provider: str = "local"  # local | siliconflow | zhipu：build_embedder 按此分发（.env 里切）
    local_embedding_model: str = "BAAI/bge-small-zh-v1.5"  # 本地中文检索模型，512 维，模型文件约 95MB（学习期离线兜底，保留）
    chat_model: str = "glm-4.6"  # 2026-12-26 实测：走 Coding Plan 套餐额度（v4 端点 200 正常）；glm-4-flash 在本 key 下报 1309 不可用
    rerank_model: str = ""  # 智谱暂无 rerank 接口，调优阶段接本地 bge-reranker 或其他服务

    # 向量库持久化目录
    chroma_dir: str = "data/chroma"


def get_settings() -> Settings:
    """配置工厂：当前直接构造，接 FastAPI 后可换成依赖注入。"""
    return Settings()
