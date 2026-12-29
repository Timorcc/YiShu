# 12 · 工具注册表 tools.py（阶段3 · 模块2）

> 状态：✅ 已完成并验收（2026-12-26）。本文件为设计存档，实测结果见文末。
> 前置已就绪：llm.py 的 ToolSpec/ToolCall（模块1 验收过）；
> 六爻排盘（模块 core/divination/liuyao/）；Retriever 门面（vector/bm25/hybrid）。
> smoke_agent.py 里已有单工具的手工映射雏形（run_tool 的 if 分支）——
> 本模块就是把它正式化：注册、分发、异常收口。

## 一、为什么这一步、解决什么问题

**ReAct 循环需要"手和眼"，但循环本身不该认识任何具体工具**——循环只该说
"执行这个名字、这些参数"，而不关心它是排盘还是检索。工具注册表就是中间层：

```
react.py（循环）──只认──→ ToolRegistry.execute(name, args) ──查表──→ 具体函数
```

好处是三个"不碰"：
1. **react.py 不碰工具细节**——工具增删改不影响循环逻辑（阶段 5 Skill
   化的直接地基）；
2. **工具函数不碰协议**——排盘/检索保持纯函数（阶段 2 的纯函数属性
   得以保留到 Agent 层），协议适配（返回值 JSON 化）在注册表做；
3. **异常不穿透循环**——任何工具炸了都收口成 `{"error": …}` 结构化结果
   回传模型（协议内的自我纠正路径：模型看到错误会换参数重试或放弃），
   循环永不因工具异常崩溃。

## 二、三个工具的契约（阶段1/2 的产出在此兑现）

### 1. get_current_time（取时间）

- 无参数 → `{date: "2026-12-26", day_ganzhi: "甲戌", month_branch: "子",
  xun_void: ["申","酉"], lunar: "丙午马年冬月十八"}`
- 在线摇卦的时间源（设计文档 10 的预留形态在此落地：ReAct 里 Agent
  先调它拿时间，再喂给排盘工具）；
- 六爻 ganzhi.py + lunar.py 的直接组合。

### 2. cast_liuyao（排盘）

- 入参二选一：`{coins: ["拆","拆","单","拆","拆","单"], day_ganzhi?, month?}`
  （手动逐爻，时间参数可由 Agent 先调 get_current_time 获得）或
  `{auto: true}`（在线摇卦：当前时间 + 随机六掷）；
- 返回：`HexagramChart.model_dump()` JSON（盘面契约——models.py 的字段名
  即模型阅读的语义，阶段 2 "契约即 prompt"的设计在此兑现）+
  `book_layout`（原书同构排版的字符串数组，方便模型直接引用格式）；
- 输入校验错误（非法爻名/非六掷）→ error 结构回传。

### 3. search_corpus（检索典籍）

- 入参：`{query, mode?: "hybrid", k?: 5, category?, is_case?}`；
- 返回：`{results: [{citation, text, is_case}], mode, k}`——**citation 就是
  引用出处**（"《增删卜易》·卷之三·求财章第六十八"），幻觉红线
  （断卦必须引用原文）的数据来源在这；
- 策略固定 chapter（阶段 1 评估结论：chapter×vector 最优）+ mode 可切
  （专名查询 bm25 强的结论一并给模型用）。

## 三、接口设计

```python
# core/agent/tools.py
class ToolRegistry:
    """注册表：spec 声明给模型看；execute 给循环用。"""
    def register(self, spec: ToolSpec, fn: Callable[[dict], str | dict]) -> None
    def specs(self) -> list[ToolSpec]                    # → llm.chat(tools=…)
    def execute(self, name: str, arguments: dict) -> str
        # 查表 → 调 fn → dict 结果 json.dumps；
        # 未知工具 / 参数缺字段 / 执行异常 一律 {"error": …} JSON 串回传

def build_default_registry(settings) -> ToolRegistry
    # 装配三件套（embedder/store/retriever 从全局配置构造——与
    # build_embedder/build_vector_store 同款工厂链）
```

关键决策：
- **结果一律 JSON 字符串**（协议要求 str）：dict 自动 dumps；
  工具内部禁止返回裸文本（结构化是模型可消费的前提，smoke_agent 已实证）；
- **参数缺字段与类型错**：不替模型猜默认（猜测失败比报错更危险），
  error 里说明"缺哪个字段、期望类型"——模型下一轮自己修；
- **注册表可裁剪**：build_default_registry 之外，测试/未来场景可只注册
  子集（如评估 ReAct 循环时只注 get_current_time 假工具）。

## 四、施工步骤

1. core/agent/tools.py：ToolRegistry + 三个工具的包装函数
   （六爻/检索的调用全走既有门面，零新逻辑）
2. tests/test_tools.py（离线）：
   - get_current_time：monkeypatch date.today → 断言干支/农历字段
   - cast_liuyao：手动六掷+癸亥日 → 盘面字段断言（复用黄金卦例口径）；
     auto 模式注种子；非法爻名 → error
   - search_corpus：EphemeralClient + 假向量（复用 #6 测试手法）→
     citation/text 结构；hybrid mode 透传
   - 注册表：未知工具 error；dict 结果自动 dumps；异常收口不穿透
3. scripts/smoke_tools.py：真实环境三工具 demo（排一个艮为山 +
   检索"求财"带出处）
4. 更新 TODO / 本存档实测结果

## 五、验收标准

- 三工具离线测试全绿；注册表分发/异常收口路径全覆盖
- 真实 smoke：cast_liuyao 排出与阶段 2 CLI 一致的盘面；
  search_corpus 返回带 citation 的结果
- 全套测试绿；lint 干净

## 学习点（预埋）

- 注册表模式是 Agent 的"依赖倒置"：循环依赖抽象接口而非具体工具——
  与 Embedder Protocol / VectorStore 门面一脉相承，项目第三次用同一思想
- 工具返回值设计给"模型"读而不是给人读：结构化 JSON + 字段名即语义
  （阶段 2 契约先行的兑现时刻）
- 错误也是工具输出：把异常变成模型可读的 error 结构，自我纠正就发生在
  协议内，而不是崩给用户

## 实测结果（2026-12-26 验收）

- **离线 12 测试全绿**（全套 139）：注册表分发/重名拒绝/异常收口
  （RuntimeError → {"error","detail"} 不穿透）/ dict 自动 dumps；
  三工具行为——get_current_time（monkeypatch 今天 → 甲戌/子月/申酉空/
  冬月十八）、cast_liuyao（黄金卦例艮为山口径断言 + auto 注种子 +
  三种非法输入全部 error 收口）、search_corpus（假 Retriever 验证
  citation 包装与 k/where/mode 透传、缺 query 收口）
- **真环境 smoke 全过**（scripts/smoke_tools.py）：三工具实跑——
  排盘输出与阶段 2 CLI 逐爻一致（艮为山/世6应3/子丑空），
  检索 top3 全带《增删卜易》citation 且命中求财章完整卦例
- 实现要点兑现：search 的 retriever **懒构造**（注册时不加载 bge/
  不建 BM25 索引，首次检索才就绪）；cast_liuyao 的 auto 模式注入
  rng（可复现）；全部异常路径收口成模型可读 error

产出：core/agent/tools.py（ToolRegistry + make_×3 工厂 +
build_default_registry）/ tests/test_tools.py（12）/
scripts/smoke_tools.py
