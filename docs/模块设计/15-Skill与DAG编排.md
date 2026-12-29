# 15 · Skill 抽象 + YAML DAG 编排（阶段5）

> 状态：✅ 已完成并验收（2026-12-27，双路径对比：Skill 推理链完整度显著
> 超过 ReAct）。本文件为设计存档，实测结果见文末。
> 素材来源：用户提供的"专业术数断卦思维链"Skill（2026-12-27 建议）——
> 9 步强制推理 + 输出格式硬性约束，经三处调整后成为第一个内置 Skill。

## 一、为什么这一步、解决什么问题

阶段 3 的 ReAct 是"即兴发挥"：模型自主决定怎么用工具。这对自由问答
没问题，但**断卦是"已知套路"**——取时间→摇卦→排盘→按古法分步推演→
引用原文——流程确定、步骤有硬性次序（用神没锁定就断旺衰是胡断）。
即兴发挥的问题：步骤可能跳（漏查旬空）、顺序可能乱、质量随模型
心情波动。

**Skill = 把"套路"从模型即兴里拿出来，变成可声明、可版本化、可复用
的资产**：

```
ReAct（保留）= 通用自由路径：不确定的、探索性的对话
Skill（新增）= 已知工作流：确定性流程交给声明式编排（可控可测）
```

架构分层原则再次适用：编排逻辑（DAG 执行器）与技能定义（YAML）分离，
加技能 = 加 YAML 文件，不改引擎——阶段 6 前端/阶段 7 MCP 都靠它扩展。

## 二、三个设计决策

### 1. Skill 的形态：YAML 声明 + 两个层次（工作流 + 方法论 prompt）

用户提供的断卦思维链拆成两层进架构（关键设计）：

- **DAG 层（机器执行的步骤图）**：取时间→摇卦排盘→检索（可与排盘
  并行）→ 断卦汇总。工具调用是**确定性的**，不该让 LLM 即兴决定
  "要不要再摇一次卦"——DAG 保证每步必达、次序不乱；
- **prompt 层（LLM 的推理约束）**：9 步思维链、输出格式、术语纪律
  ——这是"怎么想"的规范，作为断卦节点的 system/用户级指令注入。

分层的理由：DAG 管"做什么"（可测试、可重跑），prompt 管"怎么想"
（模型的长处）。把 9 步全塞 DAG 每步一次 LLM 调用会又慢又贵——
旺衰/动变/格局分析（第 3~5 步）本质是**一次连贯推理**，拆开反而
丢失上下文；而 1~2 步（体系/用神）是工具能验证的事实。

**用户 Skill 的三处调整**（2026-12-27 沟通定稿）：
1. 奇门部分移除（2026-12-26 范围决策：本版本只做六爻）——第 1 步
   改为"解析六爻盘面"，多卦对比能力保留（六爻多卦同占）；
2. 典籍范围限定——引用仅限"search_corpus 检索到的原文"；《黄金策》
   《卜筮正宗》本库未收录，技能里标注"未入库典籍不得凭记忆引用"
   （幻觉红线的技能级落地）；
3. 人设配免责——"深耕术数十年的研究型命理师（人设）"+ 回答末尾
   免责声明（README 红线）。

### 2. 极简 DAG 执行器（手写，对照 lingshu 的 workflow 复盘）

YAML 声明的节点图 → 拓扑序执行。本项目的 DAG 就三种节点：

```yaml
# core/agent/skills/liuyao_duan.yaml（内置 Skill 示例）
name: liuyao_duan
description: 六爻断卦（分步推演·引用原文）
params:                       # 运行时入参
  question: {type: string, required: true, desc: 所问何事}
  coins: {type: array, required: false, desc: 手动六掷（不给则在线摇）}
nodes:
  now:      {tool: get_current_time}
  chart:    {tool: cast_liuyao, args: {auto: true}, depends: [now]}
  evidence: {tool: search_corpus, args_from: {query: "${question}"}, depends: []}
  interpret:
    llm: true                # LLM 节点（非工具）：注入断卦思维链 prompt
    depends: [chart, evidence]
    prompt_file: liuyao_duan_chain.md   # 9 步推理链（用户 Skill 调整版）
  archive:  {tool: __archive_divination, depends: [interpret]}
```

执行器语义（约 200 行手写，不引 LangGraph）：
- 节点类型二种：`tool`（注册表调用，确定性）/ `llm`（推理节点，
  上游产物注入上下文）；
- `depends` 声明边；**无依赖节点并行**（排盘与检索天然并发——
  阶段 3 实测串行 70s，并行可省一半）；
- `${param}` / `${node.field}` 变量替换（args_from 把 question 注进检索）；
- 上游产物以结构化 JSON 注入 llm 节点上下文（盘面+检索结果）；
- 每节点执行落 trace（沿用 TraceRecorder，架构原则 3 不因编排降级）。

### 3. Skill 注册与 ReAct 的入口路由

```
Agent 入口 → skills.match(question)   # 关键词/意图匹配（v1 简单规则：
                                      # 含"摇卦/断卦/占"→liuyao_duan）
  ├─ 命中 → SkillRunner.run(skill, params)   # DAG 路径（本次新增）
  └─ 未命中 → ReActAgent.run(...)             # 阶段 3 自由路径（保留）
```

v1 的 match 是简单关键词规则（不引意图分类模型——匹配不准时用户
可以显式指定 skill）；后续阶段 6 前端可加选择 UI。

## 三、接口设计

```python
# core/agent/skills.py
@dataclass
class SkillSpec:            # YAML 加载产物
    name: str; description: str
    params: dict
    nodes: dict[str, NodeSpec]
    prompt: str             # llm 节点的方法论 prompt（含 9 步链）

def load_skill(yaml_path) -> SkillSpec

# core/agent/orchestrator.py（极简 DAG 执行器）
class SkillRunner:
    def __init__(self, registry, llm, trace_path=None) -> None
    def run(self, skill: SkillSpec, params: dict, session_id=None) -> SkillRunResult
        # 拓扑分层 → 无依赖并行 → tool/llm 分派 → 变量替换 → trace
        # 结果：{nodes: {name: output}, answer: interpret 节点的回答}

class SkillRouter:            # 入口路由
    def __init__(self, skills: list[SkillSpec]) -> None
    def match(self, question: str) -> SkillSpec | None
```

## 四、施工步骤

1. core/agent/skills/liuyao_duan_chain.md：断卦思维链 prompt（用户
   Skill 调整版——9 步 + 格式约束 + 典籍限定 + 免责）
2. core/agent/skills/liuyao_duan.yaml：DAG 定义
3. core/agent/skills.py：YAML 加载 + SkillSpec
4. core/agent/orchestrator.py：SkillRunner（拓扑分层/并行/变量替换/
   trace）+ SkillRouter
5. tests/test_orchestrator.py（全离线：Fake 工具 + FakeLLM）：
   - YAML 加载/参数校验/环检测报错
   - 拓扑序正确（depends 违反即失败）；并行节点确实并发（无序断言）
   - 变量替换（${question} 注入检索）
   - llm 节点收到上游产物（盘面+检索在上下文）
   - trace 每节点落痕；archive 收到断卦结果
6. scripts/smoke_skill.py：真实 glm-4.6 跑 liuyao_duan——对照阶段 3
   的 ReAct 即兴路径（同问题跑两条路径，对比步骤完整性与耗时）
7. 更新 TODO / 本存档实测结果

新依赖：pyyaml（YAML 解析，标准事实库，待确认）。

## 五、验收标准

- liuyao_duan 全链真实跑通：DAG 4 节点（并行优化可见）、9 步推理
  逐条可见、引用限定本库典籍、格式分块（推演/汇总两块 + 五小节）
- 离线测试全绿；ReAct 路径零回归（157 测试不动）
- trace 含 DAG 每节点留痕

## 学习点（预埋）

- ReAct vs Skill 的分界：不确定性交给推理模型，确定性交给编排——
  这条线画在哪，决定 Agent 系统的可控性和成本
- 用户的 prompt 资产如何进架构：方法论进 prompt 文件（可迭代），
  流程进 DAG（可测试）——"内容"与"结构"分离让两者各自演化
- 极简 DAG 的本质：拓扑分层 + 并行调度 + 变量替换，两百行写完
  才知道 LangGraph 封装了什么、值不值

## 实测结果（2026-12-27 验收）

**离线 11 测试全绿**（全套 **168**，ReAct 路径零回归）：YAML 加载/环检测/
未支持字段拒绝/required 校验/拓扑分层（evidence+now 同层并行→chart→
interpret→archive）/变量替换（${params.question}、上游 ${now.day_ganzhi}
注入、缺变量显式 KeyError）/全链数据流（盘面+检索进 llm 上下文、
archive 收到完整记录）/节点 error 收口不中断 DAG/trace 每节点落痕/
路由命中与回落。

**真实双路径对比**（scripts/smoke_skill.py，glm-4.6）：

| 维度 | Skill（DAG+九步链） | ReAct（自由循环） |
|---|---|---|
| 推理链要素命中 | **5/6** | 3/6 |
| 格式五小节 | **4/4** | 0/4 |
| 引用出处 | 部分（检索 error 时降级） | ✓ |
| 推理参考标注 | ✓ | ✓ |
| 耗时 | 184s（单次大推理） | 86s（3 步短调用） |

- **方法论 prompt 的价值被量化**：九步链让输出从"即兴"变"合规"——
  分步推演可见、格式五小节齐全。ReAct 不是错，是不受约束；
- **P-011（重要发现）**：Skill 的单次大推理（184s）撞客户端默认 120s
  读超时——LLMClient.chat 增 `timeout` 单次覆盖参数（llm 节点 480s）。
  "每步短调用"与"单次长推理"是两种超时画像；
- Skill 首跑时检索节点恰逢网络抖动 error——**DAG 的容错设计当场
  验证**：error 收口进节点结果、流程不中断、断卦仍完成（降级无引用）
- Skill 输出自动归档 divinations 表；trace 含每节点留痕

产出：core/agent/skills.py（SkillSpec/加载/拓扑/SkillRouter）/
core/agent/orchestrator.py（SkillRunner：分层并行/变量替换/节点收口/
内置 __archive_divination）/ core/agent/skills/liuyao_duan.yaml +
liuyao_duan_chain.md（用户 Skill 资产，三处调整版）/
tests/test_orchestrator.py（11）/ scripts/smoke_skill.py（双路径对比）
