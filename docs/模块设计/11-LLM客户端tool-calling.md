# 11 · LLM 客户端 + 工具调用协议（阶段3 · 模块1）

> 状态：✅ 已完成并验收（2026-12-26）。本文件为设计存档，实测结果见文末。
> 前置侦察（2026-12-26 glm-4.6 实测，套餐额度）：
> ① 单轮 tool-calling 全通——`finish_reason: "tool_calls"`，
>   `tool_calls[0].function.arguments` 是**字符串化 JSON**（需二次解析），
>   带 call id；
> ② 多轮闭环全通——tool 结果以 `role: "tool"` + `tool_call_id` 回喂 →
>   模型正确收尾（`finish_reason: "stop"`）并准确理解返回值语义
>   （实测：甲戌日+旬空申酉 被正确复述）。

## 一、为什么这一步、解决什么问题

**阶段 3 的地基**：ReAct Agent 的"行动"全靠 function calling 协议——
没有可靠的 LLM 客户端，后面的工具注册表、ReAct 循环、断卦 demo 都是
空中楼阁。本模块只解决一件事：**把 glm-4.6 的 chat completions +
tool calls 封装成一个可离线测试、可注入依赖的 Python 接口**。

延续项目的"手写不引高层封装"约定（架构文档 §2）：手写 httpx 客户端
吃透 OpenAI 兼容协议的 tool-calling 细节（参数是字符串化 JSON、
call_id 贯穿请求与响应、finish_reason 三态），之后看任何框架的
agent 封装（LangChain 的 create_tool_calling_agent 等）都不再是黑盒。

**侦察揭示的三个协议事实**（全部进设计）：

1. **arguments 是字符串不是 dict**——`json.loads` 解析失败要有兜底
   （模型偶尔会产出不合法 JSON），解析失败把原文回传给模型重试是
   协议内的自我纠正路径，不能崩；
2. **call_id 必须贯穿**——assistant 消息里的 tool_calls 与 tool 结果
   的 tool_call_id 一一对应，id 错位模型会困惑；
3. **finish_reason 是循环控制信号**——"stop"=可收尾、"tool_calls"=
   还有工具要调、"length"=被 max_tokens 截断（要显式处理，静默截断
   的断卦输出是幻觉来源之一）。

## 二、接口设计

```
core/agent/llm.py
├── ChatMessage       # 消息模型：role(user/assistant/tool) + content
│                      + tool_calls（仅 assistant）+ tool_call_id（仅 tool）
├── ToolCall          # 工具调用请求：id + name + arguments(dict，已解析)
├── ToolSpec          # 工具声明：name + description + parameters(JSON Schema)
├── LLMResponse       # content + tool_calls + finish_reason + usage（留痕用）
└── LLMClient(Protocol)          # 阶段4+ 可换实现（如接入 rerank、别的模型）
    def chat(self, messages, tools=None, *, temperature=0.3) -> LLMResponse
class GlmClient(LLMClient)      # 手写 httpx 客户端
def build_llm(settings, http_client=None) -> LLMClient   # 工厂（测试注入用）
```

设计要点：

- **LLMClient 是 Protocol**（与 Embedder 同款）——将来接 rerank/换模型/
  加流式，调用方（react.py）零改动；
- **messages 用 pydantic 模型**（ChatMessage）而不是裸 dict——类型即
  协议文档，序列化细节（tool_calls 怎么摆、tool_call_id 在哪）收在
  模型的 dump 方法里，调用方不碰 dict 拼装；
- **temperature 默认 0.3**：断卦要引用原文，输出偏保守；可调；
- **usage 留痕**：LLMResponse 携带 token 用量——架构原则 3（trace 第一天
  入库）从这里开始：每次 LLM 调用的输入输出与耗时都是后续可观测性
  模块的原料（本模块先把数据带出来，入库在 react.py 一并做）；
- **重试与超时**：网络错误 2 次重试（httpx 自带 transport 级），
  429/5xx 抛统一 LLMError（与 EmbeddingError 同款模式——上层只认一种异常）。

## 三、怎么干

### 施工步骤

1. core/agent/llm.py：四个数据模型 + GlmClient + 工厂
2. tests/test_llm.py（全离线，httpx.MockTransport 手法与 test_embeddings.py
   完全同款——阶段 1 沉淀的测试基建直接复用）：
   - 正常对话（无工具）：content 返回、finish_reason=stop
   - 工具调用：tool_calls 解析（字符串化 JSON→dict）、call_id 贯穿
   - **非法 JSON arguments 兜底**：MockTransport 返回坏 JSON → 不崩，
     保留原文进 raw_arguments 供上层重试
   - 多轮消息序列化：user/assistant(tool_calls)/tool 三角色 dump 成
     OpenAI 兼容格式（对照侦察抓包的真实格式）
   - 错误：401/429/网络异常 → LLMError；超长截断 finish_reason=length
   - temperature/max_tokens/model 透传
3. scripts/smoke_agent.py：真实 glm-4.6 端到端自检——**最小工具闭环
   demo**：内置 get_day_ganzhi 工具（调用六爻 ganzhi.py），模型自主决定
   调它回答"2026-12-26 的日干支"（即侦察第二发的脚本化版本，
   验证手写客户端在真实协议下跑通）
4. 更新 TODO / 本存档实测结果

### 不做（本模块边界）

- 不做 ReAct 循环（react.py 下一模块）——本模块只做"单次调用+协议"
- 不做 trace 入库（react.py 一并做，本模块只携带 usage 数据）
- 不做多工具注册表（tools.py 下一模块，本模块接受任意 ToolSpec 列表）

## 四、验收标准

- 离线测试全绿（协议解析/兜底/序列化/错误路径全覆盖）
- smoke_agent.py 真实跑通：模型自主调用 get_day_ganzhi 并正确复述
  甲戌日/旬空申酉（与侦察实测一致）
- 全套测试绿；lint 干净

## 学习点（预埋）

- OpenAI 兼容 tool-calling 协议的三个易错点（字符串化 JSON / call_id
  贯穿 / finish_reason 三态）——手写一遍才真正记住
- Protocol + 工厂注入：外部依赖（网络服务）的测试手法与 embeddings
  完全同构——项目内第三处复用（embedding/vector_store/llm），这套
  模式已经是项目的肌肉记忆
- "先侦察后设计"：两个 curl 级实验把协议不确定性清零，设计文档里
  每个 API 字段都有实测依据

## 实测结果（2026-12-26 验收）

- **离线测试 10 个全绿**（MockTransport 手法第三处复用）：正常对话/参数
  透传、协议三事实（字符串化 JSON 解析 / call_id 贯穿序列化 / length
  暴露）、非法 JSON 兜底（不崩、raw 保留）、401/网络错误 → LLMError、
  工厂注入。全套 **127 测试绿**，lint 干净。
- **真实端到端 smoke 通过**（scripts/smoke_agent.py，glm-4.6 套餐额度）：
  模型自主调用 get_day_ganzhi("2026-12-26") → 回传 {"甲戌","申酉空"} →
  正确收尾，且**准确理解工具返回的领域语义**——主动解释了"甲戌旬首、
  十天轮完十二支余申酉故空亡、出旬填实应验"，说明工具返回结构化
  JSON（设计里 ToolResult 用 JSON 字符串的决策）对模型是可消费的。
- 耗时记录：两轮调用 + 一次工具执行，总耗时秒级；usage 留痕字段
  （total_tokens）已带回——阶段 3 react.py 的 trace 原料就位。

产出：core/agent/llm.py（ChatMessage/ToolCall/ToolSpec/ToolResult/
LLMResponse + GlmClient + LLMClient Protocol + build_llm）/
tests/test_llm.py（10 测试）/ scripts/smoke_agent.py（真实协议闭环）
