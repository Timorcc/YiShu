# 14 · 短期 + 长期记忆（阶段4）

> 状态：✅ 已完成并验收（2026-12-27，真实两轮对话一次通过）。本文件为
> 设计存档，实测结果见文末。
> 前置已就绪：阶段 3 的 trace JSONL（data/traces/）已有真实数据
> （smoke 实跑 8 行）；架构文档定稿选型"SQLite 起步，SQLAlchemy 写法
> 随时平移 Postgres"——本阶段兑现。

## 一、为什么这一步、解决什么问题

阶段 3 的 Agent 是**无状态**的：每次 `run()` 从零开始。三个真实痛点
（每个都是用户可感知的功能缺口）：

1. **追问断链**：用户断完卦问"刚才那卦的应期怎么解？"——新 run 里
   模型根本不知道"刚才那卦"是什么（短期记忆缺失）；
2. **历史卦例不可查**：架构文档承诺"卦例历史复盘"能力——摇过的卦、
   断过的语，用完即丢，无法"翻出上个月占财运那卦看看准不准"
   （长期记忆缺失）；
3. **trace 只在文件里**：阶段 3 的 JSONL 落痕是"先文件后库"的过渡
   形态，架构原则 3 要求"留痕**入库**"——可查询、可统计（如"本周
   模型 tokens 消耗"）需要结构化存储。

## 二、设计决策（四个）

### 1. 两层记忆分治——"上下文"与"档案"是两种东西

- **短期记忆 = 对话上下文**：当前会话内的消息序列（含工具调用与结果）。
  本质是"工作记忆"，随会话生死；
- **长期记忆 = 结构化档案**：跨会话持久的事实记录（每次占卦的
  盘面/问题/断语/引用）。本质是"经历"，只增不改。

混为一谈（把全部历史塞进 prompt）会导致上下文爆炸且检索困难——
分治后短期靠**管理**（窗口/摘要），长期靠**查询**（SQL）。

### 2. 短期记忆：滑动窗口 + 盘面锚定摘要

多轮对话的上下文管理策略，按 token 预算做：

- **窗口**：最近 N 轮消息原样保留（默认 12 条）；
- **摘要**：超窗的部分压缩成一段摘要注入 system 尾部——摘要由 LLM
  生成，但**盘面事实不进摘要**（卦盘是结构化事实，摘要会失真）：
  盘面 JSON 始终以完整形态钉在上下文（"盘面锚定"）——追问场景
  "刚才那卦"永远可答；
- 工具结果（检索原文片段）超窗即丢——它们可重新检索，不值得占窗口。

### 3. 长期记忆：三张表 + 全量留痕（SQLite + SQLAlchemy）

```
sessions      会话：id/created_at/title(首问截断)
divinations   占卦档案（长期记忆主体）：
              session_id/question/ben_gua/bian_gua/palace/
              day_ganzhi/month/chart_json/model_dump/answer/citations_json
              created_at
trace_events  留痕入库（阶段3 JSONL 的结构化平移）：
              run_id/step/type/payload_json/ts
```

- **divinations 是"卦例历史复盘"的数据地基**：记录问什么、摇出什么、
  断出什么、引用了什么——将来复盘"准不准"就在这表上做；
- trace_events 与 JSONL 字段一一对应（平移不改语义，渐进策略兑现）；
- SQLAlchemy ORM（非裸 SQL）：写法随架构文档承诺随时平移 Postgres。

### 4. Agent 接入：run() 增 session 维度（向后兼容）

```python
class ReActAgent:
    def run(self, user_message, *, session_id=None, …) -> AgentRun
        # session_id 给定 → 加载该会话历史（短期记忆）拼进 messages；
        # 结束后：占卦结果写 divinations、trace 写 trace_events

class SessionManager:                    # 短期记忆
    def load_context(self, session_id) -> list[ChatMessage]   # 窗口+摘要+盘面锚定
    def append_turn(self, session_id, user_msg, agent_answer)  # 会话内追加

class DivinationArchive:                 # 长期记忆
    def save(self, record: DivinationRecord) -> int
    def recent(self, limit=10) -> list[DivinationRecord]
    def by_gua(self, ben_gua: str) -> list[…]

class TraceStore:                        # trace 入库
    def save_run(self, run: AgentRun) -> None    # JSONL 平移
    def stats(self) -> dict                       # tokens/次数统计
```

不做成"工具"（不注册进注册表）：记忆是 Agent 的**基础设施**，
不是模型主动调用的能力——模型不该有"删历史"的权力。

## 三、施工步骤

1. core/db/models.py：SQLAlchemy 三表 ORM（SQLite 起步）
2. core/agent/memory.py：SessionManager（窗口+摘要+盘面锚定）+
   DivinationArchive + TraceStore
3. ReActAgent.run 扩展 session_id 参数（默认 None = 无状态旧行为，
   阶段 3 测试零改动——向后兼容验证）
4. tests/test_memory.py（SQLite 内存库 :memory: 离线测）：
   - 会话：多轮上下文窗口/摘要触发/盘面锚定不丢
   - 档案：save/recent/by_gua 往返；chart_json 完整可还原
   - trace：AgentRun 入库后按 run_id 可查；stats 聚合正确
   - Agent 集成：FakeLLM 队列两轮对话，第二轮能"看到"第一轮
5. scripts/smoke_memory.py：真实 glm-4.6 两轮对话 demo——
   第一轮摇卦断卦，第二轮追问"刚才那卦的世爻是什么"（阶段 4 的
   功能性验收场景），档案与 trace 双双入库
6. 更新 TODO / 本存档实测结果

新依赖：sqlalchemy（架构文档定稿选型，待用户确认引入）。

## 四、验收标准

- 追问场景通过：第二轮回答正确引用第一轮的卦盘（不重新摇卦！）
- 三表入库数据完整可查（divinations 含完整 chart_json）
- 阶段 3 无状态行为零回归（149 测试全绿）
- trace stats 可回答"本次会话消耗了多少 tokens"

## 学习点（预埋）

- 记忆分治：上下文管理与持久档案是正交问题——一个靠管理策略、
  一个靠存储查询，混着做两头都做不好
- "可平移"的写法兑现：SQLite→Postgres 只换连接串——ORM 的意义在
  阶段 4 从口号变成代码事实
- 盘面锚定不进摘要：结构化事实与叙述性文本的记忆策略不同——
  事实要保真（钉住），叙述可压缩（摘要）

## 实测结果（2026-12-27 验收）

- **离线 8 测试全绿**（全套 **157**，阶段 3 无状态行为零回归）：
  会话窗口/盘面锚定（超窗 20 条消息后卦盘保真注入）/档案往返
  （chart_json 完整、by_gua 查询）/trace 入库统计/Agent 两轮集成
  （第二轮上下文可见第一轮）/纯闲聊不建档
- **真实两轮对话一次通过**（scripts/smoke_memory.py，glm-4.6）：
  第一轮在线摇卦（离为火变天雷无妄，5 步 70s）→ 第二轮追问
  "刚才那卦的世爻/旬空"——**1 步直答零工具调用**，世爻兄弟巳火/
  旬空申酉全部来自第一轮盘面；回答还主动区分"取自先前排盘"与
  "推理参考"——记忆的保真度让模型自己就守住了红线
- **双库落盘**：divinations 1 条（问/卦/引用 9 处/chart_json 完整）、
  trace_events 13 行（2 次运行，tokens 22667 可统计）——data/yishu.db
- 实现要点：`build_agent(with_memory=True)` 注入记忆三件套（默认关闭，
  阶段 3 用法不变）；记忆不注册为工具（模型无"管理记忆"权力）；
  SQLAlchemy ORM 全程（SQLite→Postgres 只换连接串）

产出：core/db/models.py（三表 ORM + build_engine）/ core/agent/memory.py
（SessionManager/DivinationArchive/TraceStore + build_memory）/
react.py 扩 session_id（向后兼容）/ tests/test_memory.py（8）/
scripts/smoke_memory.py（两轮对话验收 demo）
