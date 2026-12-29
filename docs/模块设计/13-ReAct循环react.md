# 13 · ReAct 循环 react.py + trace 留痕（阶段3 · 模块3）

> 状态：✅ 已完成并验收（2026-12-26，含真实端到端断卦 demo）。本文件为
> 设计存档，实测结果见文末。
> 前置已就绪：llm.py（协议三事实+LLMResponse.finish_reason）、tools.py
> （注册表：execute 收口异常、specs 给声明）、六爻排盘、Retriever 门面。
> 本模块把它们缝合成完整 Agent——阶段 3 剩余的核心件。

## 一、为什么这一步、解决什么问题

**ReAct（Reason + Act）的本质**：让 LLM 在"推理"与"行动"之间交替——
模型看到用户问题 → 思考该用什么工具 → 发起调用 → 观察工具结果 →
继续思考 → … → 直到能给最终回答。前两个模块已备好零件：

```
              ┌─────────────── ReAct 循环（本模块）───────────────┐
              │                                                    │
用户问题 ──→ │ [思考] llm.chat(messages, tools)                    │
              │   ├─ finish_reason=tool_calls → 执行工具 → 观察 ──→ │（回到思考）
              │   └─ finish_reason=stop        → 最终回答 ──→ 出  │
              └────────────────────────────────────────────────────┘
```

要解决的四个工程问题（每个都对应"没有它会发生什么"）：

1. **死循环保护**：模型可能反复调用同一工具不收敛——max_steps 上限
   （默认 8），到顶强制收尾并告知模型"步数用尽，请基于已有信息作答"——
   没有它，一次失控就是无限 API 账单；
2. **截断处理**：finish_reason=length（模块 1 显式暴露的那个）——
   被截断的回答直接丢弃重试一次（提高 max_tokens），再截断则带
   "[截断]" 标记返回——静默输出半截断卦是幻觉来源；
3. **trace 留痕**（架构原则 3 红线："Agent 的工具调用、召回结果、思考
   步骤、耗时必须留痕入库"）：每步 LLM 输入输出/工具名+参数+结果/
   耗时，先落 JSONL 文件（data/traces/）——**本模块做"落痕"**，
   SQLite 入库是阶段 4 记忆模块顺带的事（先有数据源再谈存储形态）；
4. **坏 JSON 参数的自我纠正**：模块 1 保留的 raw_arguments 在这里用——
   arguments 解析失败的工具调用，把"参数 JSON 不合法"作为 error 结果
   回传，模型看到会自己修——协议内自愈，循环不崩。

## 二、接口设计

```python
# core/agent/react.py
@dataclass
class AgentStep:          # trace 的最小单元（一个循环步）
    step: int
    llm_response: LLMResponse      # 含 content/tool_calls/finish_reason/usage
    tool_calls_executed: list[dict] # [{name, arguments, result, elapsed_ms}]
    elapsed_ms: int

@dataclass
class AgentRun:           # 一次完整 Agent 运行
    answer: str                    # 最终回答（finish_reason=stop 的 content）
    steps: list[AgentStep]         # 全部循环步（trace 数据）
    total_ms: int
    truncated: bool                # 是否遭遇 length 且重试仍截断

class ReActAgent:
    def __init__(self, llm: LLMClient, registry: ToolRegistry, *,
                 max_steps: int = 8, max_tokens: int = 4096) -> None
    def run(self, user_message: str, *, system_prompt: str | None = None,
            trace_path: Path | None = None) -> AgentRun
        # trace_path 给则每步 append JSONL（data/traces/{ts}.jsonl）

def build_agent(settings, *, max_steps=8) -> ReActAgent
    # 工厂：build_llm + build_default_registry 一次装配
```

**system_prompt 的职责**（断卦场景专用，本模块提供默认版）：

- 身份：六爻断卦助手（学习用途，免责声明——README 红线）；
- **幻觉红线**：断卦结论必须引用 search_corpus 返回的 citation 原文；
  无典籍支撑的推理必须显式标注"无典籍原文支撑，属于推理参考"；
- 工具纪律：排盘前先取时间（手动六掷则要求用户提供）；检索模式选择
  建议（专名用 bm25——阶段 1 评估结论进 prompt）。

循环本体（伪码）：

```
messages = [system?, user]
for step in 1..max_steps:
    resp = llm.chat(messages, registry.specs())
    if resp.finish_reason == "tool_calls":
        messages.append(assistant(content=resp.content, tool_calls=resp.tool_calls))
        for tc in resp.tool_calls:
            result = registry.execute(tc.name, tc.arguments)   # 异常已在注册表收口
            messages.append(tool(tool_call_id=tc.id, content=result))
        trace.record(step, resp, executions, elapsed)          # 留痕
        continue
    if resp.finish_reason == "length": → 重试/标记（处理 2）
    answer = resp.content; trace.record(...); break
else: → 步数用尽：追加提示词再问一轮，把"已有信息整理作答"作为 answer
```

## 三、施工步骤

1. **core/obs/trace.py**（迷你版，先文件后入库）：TraceRecorder——
   JSONL 追加写 + 计时；字段含 usage（模块 1 带出的 token 数在此落账）
2. **core/agent/react.py**：AgentStep/AgentRun/ReActAgent/build_agent +
   默认 system_prompt（断卦纪律版）
3. **tests/test_react.py**（全离线，FakeLLM 脚本化响应——按调用序返回
   预设 LLMResponse 队列）：
   - 直答：单步 stop → answer/steps=1
   - 单工具：tool_calls → 执行（Fake 注册表记录调用）→ stop
   - 多工具连环：两轮 tool_calls 再收尾（模拟"取时间→排盘→检索→答"）
   - 死循环保护：FakeLLM 永远返回 tool_calls → max_steps 截停有 answer
   - length 重试：首答截断 → 重试一次 stop；再截断 → truncated=True
   - trace JSONL：文件产出且字段齐全（step/usage/elapsed）
4. **scripts/smoke_react.py**：真实 glm-4.6 端到端——"在线摇一卦问
   近期财运，断卦并引用原文"全流程（阶段 3 的预验收 demo）+ trace
   文件实产出
5. 更新 TODO / 本存档实测结果

## 四、验收标准

- 离线测试全绿（六类场景含边界）
- 真实端到端：Agent 自主完成 取时间→摇卦排盘→检索→**引用原典断卦**
  全链路，回答含 citation；trace 文件落盘可读
- 断卦输出符合红线：引用原文 or 显式标注"推理参考"
- 全套测试绿；lint 干净

## 学习点（预埋）

- ReAct 的"循环控制信号"就是 finish_reason——协议设计（模块 1）直接
  决定循环实现（本模块）：好的底层抽象让上层逻辑变薄
- trace 与执行分离（TraceRecorder 独立类）：先文件后库，数据形态稳定
  后再平移 SQLite——与"SQLite→pgvector 平移"同款渐进策略
- Fake 队列测试法：脚本化 LLM 响应让"多轮循环"成为确定性测试对象——
  第三处复用项目的外部依赖注入思想（embedding/llm/react）

## 实测结果（2026-12-26 验收）

- **离线 10 测试全绿**（全套 **149**）：直答/单工具/三工具链
  （取时间→排盘→检索的完整链模拟）/system prompt 默认与显式关闭/
  四保护（max_steps 死循环截停、length 重试一次、再截断标记 truncated、
  坏 JSON 参数 error 自愈不进注册表）/trace JSONL 字段与 run_id 串联
- **真实端到端一次通过**（scripts/smoke_react.py，glm-4.6）："在线摇卦
  占近期求财"一句话 → Agent 自主 3 步完成全链路：
  ① cast_liuyao(auto)+get_current_time 并行调用 → ② 两次 search_corpus
  （一次查"财旺福兴"、一次查"兄弟持世忌神"——模型自主做了正反两面
  检索）→ ③ 收尾回答
- **断卦质量符合全部红线**：4 处原文引用全部带
  《增删卜易》·卷之三·求财章第六十八 出处；应期部分主动标注
  "无典籍原文支撑，属于推理参考"；末尾免责声明。排盘信息
  （旬空申酉、应爻父母丑土动）完全来自工具返回——模型没有自行推算
- **trace 落盘验证**：8 行 JSONL（run_id 串联），每步 LLM 耗时/token、
  工具耗时全留痕；总耗时 50.5s 中 LLM 28.9s 占大头，检索首次 7.9s
  （BM25 索引懒构建），二次 12ms——懒构造设计的收益可见
- 实现修正一处：system_prompt 的 None/空串语义（None=用默认、
  ""=显式关闭）按设计文档语义对齐

产出：core/obs/trace.py（TraceRecorder：JSONL 追加+计时）/
core/agent/react.py（AgentStep/AgentRun/ReActAgent/build_agent +
默认断卦纪律 system prompt）/ tests/test_react.py（10）/
scripts/smoke_react.py（端到端 demo）
