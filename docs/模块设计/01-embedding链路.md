# 01 · Embedding 链路（阶段1 · 任务E）

> 状态：✅ 已完成并实跑验收（2026-12-26）。本文件为设计存档，供复盘。

## 一、为什么需要这一步

RAG 的前提是语义检索：把文本变成高维空间里的点，语义相近 = 距离相近。
embedding 就是"文本 → 坐标"的翻译官，是入库（任务#5）和检索（任务#6）
的共同前置——不打通它，后面整条链全卡。

## 二、解决什么问题

问题：智谱 embedding-3 **不在 Coding Plan 套餐内**（实测 429/1113 余额不足），
按量付费需充值。三条路对比：

| 方案 | 成本 | 效果 | 结论 |
|---|---|---|---|
| 智谱 embedding-3 充值 | 全本入库约几分钱，10 元够阶段1 | 最好 | 留作评估期对比基线 |
| 硅基流动 bge-m3 | 免费但需注册账号 | 好 | 备选 |
| **本地 bge-small-zh-v1.5** | **免费离线不限速** | 够用（512 维） | **选定**：实验期可反复跑零成本 |

## 三、怎么干（四个设计决策）

1. **查询侧指令前缀 `is_query`**：bge 系是非对称检索模型，训练时查询侧统一带前缀
   "为这个句子生成表示以用于检索相关文章："，文档侧不带；推理必须复现同样的
   输入分布，否则检索质量无声下降。协议 `embed(texts, *, is_query=False)` 把
   "查询/文档是两种角色"显式进接口；智谱客户端加同名参数但忽略（对称模型）。
2. **归一化输出**：`normalize_embeddings=True`，模长拉成 1。此后余弦相似度=点积，
   且与 Chroma 默认 L2 距离排序完全等价——三种度量统一，消掉一个选型坑。
3. **懒加载 + 批处理**：import 不拖 torch，首次 embed 才加载模型（数秒）；
   batch=64 按本机内存定。
4. **离线可测**：构造函数留 `model` 注入位，测试塞假 `encode()`（与 httpx.MockTransport
   拦截 HTTP 同思路），模型下载与网络全隔离在测试之外。

分发：`config.embedding_provider`（local | zhipu）→ `build_embedder` 工厂分发。
**换向量器 = 改一行配置，调用方零改动。**

## 四、结果

- 文件：core/rag/local_embeddings.py（新）/ embeddings.py（协议 + 工厂）/
  config.py（+2 字段）/ tests/test_local_embeddings.py（7 例）/ scripts/smoke_models.py（双 provider）
- smoke 实跑：bge-small-zh-v1.5 两问各出 512 维向量；glm-4.6 chat 回"连通"（套餐额度）
- 19 个测试全绿，lint 干净；模型已缓存本机，之后全程离线

## 五、学习点

- OpenAI 兼容协议是行业事实标准：手写一遍 /embeddings 客户端后，任何厂商的向量服务都不再是黑盒
- 非对称检索模型的查询指令前缀：生产中漏掉它，检索质量会无声劣化——这类 bug 不报错只掉分
- Protocol + 工厂分发：多实现切换的最低成本姿势，评估矩阵"换向量器"维度即靠它

---

## 附：硅基流动接入（2026-12-29 · provider 第二云厂商）

用户开通硅基流动账号，embedding 从本地 bge-small-zh 切到其免费档
**BAAI/bge-m3**。这是"OpenAI 兼容协议"设计的第二次验证——第一次
手写客户端时就没绑定智谱（docstring 点名硅基流动），本次接入
**核心客户端零改动**，全部落在配置层：

| 改动点 | 内容 |
|---|---|
| config.py | +siliconflow_api_key / siliconflow_base_url（api.siliconflow.cn/v1）；embedding_model 默认随 active provider |
| embeddings.py | build_embedder 三路显式分发 + **fail-fast**（未知 provider 当场报错，不静默落智谱——拼错名字打错厂商的坑） |
| smoke_models.py | key 检查按厂商化（SILICONFLOW_API_KEY / ZHIPU_API_KEY 各查各的） |
| 测试 +2 | siliconflow 接线断言（端点/模型/鉴权头/dimensions 不发）+ fail-fast 回归 |

**模型决策**：bge-m3（免费、1024 维、多语种）——对称模型**无需查询
前缀**，现有云端客户端 is_query 忽略行为恰好正确；bge-large-zh-v1.5
虽同为免费档但是非对称模型（查询侧需指令前缀），云端路径还得加代码，
放弃。本地 local 路径保留：.env 一行切回，学习期离线兜底。

**连锁反应（关键）**：维度 512→1024，**旧向量全部作废**——切换后必须
`scripts/ingest.py --rebuild` 重灌三个 collection（417+449+401 条，
bge-m3 批量 16/批，约 80 次 API 调用）；BM25 纯文本索引与 rerank
（本地 cross-encoder）不受影响。**重灌后实测（2026-12-29）**：45 条考卷重跑，最优格子 **chapter×vector
MRR 0.707 / R@10 93%**（本地 bge-small 基准 MRR 0.651，**+5.6pp**）；
chapter×hybrid 0.669。检索门面默认配置（chapter 策略）无需调整，
bge-m3 增益坐实。BM25/rerank 不受影响。

**切换流程**：用户填 SILICONFLOW_API_KEY → .env 置
EMBEDDING_PROVIDER=siliconflow → ingest --rebuild → run_eval 对比 →
重启服务。key 未填前置 provider 切换会导致检索 401，顺序不能颠倒。
（本次执行：key 实测有效（pk- 前缀，1024 维 0.3s 返回）→ 重灌
417+449+401 条 → 评估九宫格全跑 → 服务重启生效。）
