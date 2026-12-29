"""模型链路自检：验证 embedding 与 chat 配置可用。

embedding 按 config 的 embedding_provider 分发：
- local（默认）：BAAI/bge-small-zh-v1.5，首次运行自动从 HuggingFace 下载
  模型（约 95MB）；直连慢可先 export HF_ENDPOINT=https://hf-mirror.com 走镜像；
- zhipu：智谱 embedding-3（按量计费，余额需充足）。
chat 走智谱 v4（glm-4.6，Coding Plan 套餐额度）。

用法：
    uv run python scripts/smoke_models.py
"""
import httpx

from core.config import get_settings
from core.rag.embeddings import build_embedder

QUERIES = ["财持世发动，如何断吉凶？", "用神两现，取何为用？"]


def check_embedding(settings) -> None:
    embedder = build_embedder(settings)
    model_desc = settings.local_embedding_model if settings.embedding_provider == "local" else settings.embedding_model
    print(f"· embedding provider = {settings.embedding_provider}, model = {model_desc}")
    vectors = embedder.embed(QUERIES, is_query=True)
    for query, vec in zip(QUERIES, vectors):
        print(f"✓ embedding [{len(vec)} 维] {query} -> 前 4 维 {[round(x, 4) for x in vec[:4]]}")


def check_chat(settings) -> None:
    resp = httpx.post(
        f"{settings.zhipu_base_url.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {settings.zhipu_api_key}"},
        json={
            "model": settings.chat_model,
            "messages": [{"role": "user", "content": "只回复两个字：连通"}],
            "max_tokens": 512,
        },
        timeout=60.0,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    print(f"✓ chat [{settings.chat_model}] 回复：{content.strip()[:40]}")


def main() -> None:
    settings = get_settings()
    # 云端 provider 的 key 检查（2026-12-29 三厂商化）：本地免检
    provider_key = {
        "siliconflow": ("SILICONFLOW_API_KEY", settings.siliconflow_api_key),
        "zhipu": ("ZHIPU_API_KEY", settings.zhipu_api_key),
    }.get(settings.embedding_provider)
    if provider_key is not None and not provider_key[1]:
        print(f"✗ embedding 走 {settings.embedding_provider} 但未配置 {provider_key[0]}：export 或写入 .env（参考 .env.example）")
        raise SystemExit(1)
    check_embedding(settings)
    check_chat(settings)
    print("模型链路正常")


if __name__ == "__main__":
    main()
