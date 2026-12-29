"""极简 DAG 执行器：SkillSpec → 逐层并行执行（阶段5）。

设计文档：docs/模块设计/15-Skill与DAG编排.md。
手写不引 LangGraph——写完约两百行才知道框架封装了什么、值不值。

执行语义：
- 拓扑分层（skills.SkillSpec.topological_order）→ 层内节点并行
  （排盘与检索无依赖，天然并发——阶段 3 串行 70s 的优化点）；
- 节点二类分派：tool → ToolRegistry.execute（异常注册表已收口）；
  llm → 注入方法论 prompt + 上游产物，单次推理收尾；
- 变量替换：${params.x} / ${node.field} / ${auto_mode}（本 skill 的
  coins 有无决定）——替换失败（上游无此字段）即节点结果 error，
  不静默传空（猜测失败比报错危险，与 tools.py 同一纪律）；
- trace：每节点落痕（架构原则 3 不因编排降级）；
- __archive_divination：内置节点——断卦产物写 DivinationArchive
  （长期记忆，阶段 4 产出的复用）。
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from core.agent.llm import ChatMessage
from core.agent.skills import NodeSpec, SkillSpec
from core.obs.trace import TraceRecorder

_VAR_RE = re.compile(r"\$\{([^}]+)\}")


@dataclass
class SkillRunResult:
    """一次 Skill 运行。nodes = {节点名: 输出 dict}。"""

    skill: str
    answer: str = ""
    nodes: dict[str, dict] = field(default_factory=dict)
    n_steps: int = 0
    total_ms: int = 0
    errors: list[str] = field(default_factory=list)


def _substitute(template, context: dict):
    """${a.b} 变量替换。str 模板全量替换；dict 递归；缺变量抛 KeyError。"""
    if isinstance(template, str):
        def repl(m):
            key = m.group(1).strip()
            node, _, field_path = key.partition(".")
            if field_path:
                value = context.get(node, {}).get(field_path) if isinstance(context.get(node), dict) else None
            else:
                value = context.get(node)
            if value is None:
                raise KeyError(key)
            return str(value).lower() if isinstance(value, bool) else str(value)

        return _VAR_RE.sub(repl, template)
    if isinstance(template, dict):
        return {k: _substitute(v, context) for k, v in template.items()}
    if isinstance(template, list):
        return [_substitute(v, context) for v in template]
    return template


class SkillRunner:
    """DAG 执行器。registry/llm 注入（Fake 测试法第四次复用）。"""

    def __init__(self, registry, llm=None, *, trace_path: Path | str | None = None, archive=None, session_id: str | None = None, skill_prompt: str = "") -> None:
        self._registry = registry
        self._llm = llm
        self._archive = archive
        self._session_id = session_id
        self._trace_path = trace_path
        self._skill_prompt = skill_prompt  # skill.prompt（run 时若未单独给）
    def run(self, skill: SkillSpec, params: dict, layer_hook=None) -> SkillRunResult:
        """layer_hook（阶段6 SSE 用）：每层完成回调 (layer_no, names, outputs)——
        分层结构自带可观测性，观察点不改编排逻辑。"""
        # 入参校验：required 必须给（缺了不猜，明确报错）
        for pname, pdef in skill.params.items():
            if pdef.get("required") and pname not in params:
                raise ValueError(f"Skill {skill.name} 缺必填参数: {pname}")
        if not self._skill_prompt and skill.prompt:
            self._skill_prompt = skill.prompt

        recorder = TraceRecorder(self._trace_path)
        started = TraceRecorder.now_ms()
        result = SkillRunResult(skill=skill.name)
        layers = skill.topological_order()  # 环在加载后执行前暴露
        context: dict = {"params": params}
        # 本 skill 惯例：coins 有 → 手动排盘；无 → auto 在线摇
        context["auto_mode"] = "true" if not params.get("coins") else "false"

        for layer_no, layer in enumerate(layers, start=1):
            result.n_steps = layer_no
            if len(layer) > 1:
                # 层内并行（排盘与检索同层）——先全部执行完，再统一写回
                # context（并行写共享 dict 需要串行化，结果聚合更稳）
                with ThreadPoolExecutor(max_workers=len(layer)) as pool:
                    futures = {name: pool.submit(self._run_node, skill.nodes[name], context, recorder, layer_no) for name in layer}
                    for name, fut in futures.items():
                        result.nodes[name] = fut.result()
            else:
                name = layer[0]
                result.nodes[name] = self._run_node(skill.nodes[name], context, recorder, layer_no)
            # 数据流：本层产物写回 context，供下游节点/llm/归档读取
            for name in layer:
                context[name] = result.nodes[name]
            if layer_hook is not None:
                layer_hook(layer_no, layer, {name: result.nodes[name] for name in layer})

        # 断卦答案：interpret 节点输出（skill 命名约定）
        interp = result.nodes.get("interpret", {})
        result.answer = interp.get("answer", "")
        for name, out in result.nodes.items():
            if isinstance(out, dict) and out.get("error"):
                result.errors.append(f"{name}: {out['error']}")
        result.total_ms = TraceRecorder.now_ms() - started
        recorder.record(step=0, record_type="skill_summary", payload={"skill": skill.name, "n_steps": result.n_steps, "total_ms": result.total_ms, "errors": result.errors})
        return result

    # ---------------------------------------------------------------- 节点执行

    def _run_node(self, node: NodeSpec, context: dict, recorder: TraceRecorder, layer_no: int) -> dict:
        t0 = TraceRecorder.now_ms()
        output: dict
        try:
            if node.llm:
                output = self._run_llm_node(node, context)
            elif node.tool == "__archive_divination":
                output = self._run_archive_node(context)
            elif node.tool == "__verify_citations":
                output = self._run_verify_node(context)
            else:
                args = dict(node.args)
                for key, src in node.args_from.items():
                    resolved = _resolve_from(src, context)
                    if resolved is None:
                        continue  # 上游无此字段（可选参数）→ 不塞进 args，工具按缺省处理
                    args[key] = resolved
                args = _substitute(args, context)
                raw = self._registry.execute(node.tool, args)
                output = _as_dict(raw)
        except Exception as exc:  # noqa: BLE001 —— 节点级收口，DAG 不因单节点崩
            output = {"error": f"{type(exc).__name__}: {exc}"}
        elapsed = TraceRecorder.now_ms() - t0
        recorder.record(step=layer_no, record_type="node_execution", payload={"node": node.name, "kind": "llm" if node.llm else "tool", "elapsed_ms": elapsed, "has_error": "error" in output if isinstance(output, dict) else False})
        output["__elapsed_ms"] = elapsed
        return output

    def _run_llm_node(self, node: NodeSpec, context: dict) -> dict:
        """llm 节点：方法论 prompt（skill.prompt）+ 上游产物拼上下文，单次推理。"""
        if self._llm is None:
            return {"error": "llm 节点需要注入 LLM 客户端"}
        upstream = {name: out for name, out in context.items() if name not in ("params", "auto_mode")}
        facts = json.dumps(upstream, ensure_ascii=False, default=str)
        params_block = json.dumps(context.get("params", {}), ensure_ascii=False)
        messages = [
            ChatMessage(role="system", content=self._skill_prompt),
            ChatMessage(role="user", content=f"所问之事：{params_block}\n\n【排盘与检索结果】\n{facts}"),
        ]
        # P-011：九步方法论是单次长推理，默认 120s 不够——llm 节点放宽到 480s
        try:
            resp = self._llm.chat(messages, None, timeout=480.0)
        except TypeError:
            resp = self._llm.chat(messages, None)  # 兼容不支持 timeout 参数的实现
        if resp.finish_reason == "length":
            return {"answer": resp.content + "\n[回答被截断]", "truncated": True}
        return {"answer": resp.content, "finish_reason": resp.finish_reason, "usage": resp.usage}

    def _run_verify_node(self, context: dict) -> dict:
        """内置节点（阶段7 幻觉抑制）：断卦回答的引用两层核验。

        interpret 的回答 + evidence 的召回文本 → CitationGuard →
        报告进 context（archive 节点会把它写入档案 citations_verified）。
        校验失败不拦截（标注不拦截——复述改写≠幻觉）。
        """
        from core.agent.citation_guard import CitationGuard

        answer = context.get("interpret", {}).get("answer", "")
        texts = [r.get("text", "") for r in context.get("evidence", {}).get("results", [])]
        guard = CitationGuard.from_structure_json()
        report = guard.verify(answer, texts)
        return {"guard": report.to_json()}

    def _run_archive_node(self, context: dict) -> dict:
        """内置节点：断卦产物写长期档案（阶段 4 的 DivinationArchive 复用）。"""
        if self._archive is None:
            return {"error": "archive 节点需要注入 DivinationArchive"}
        chart = context.get("chart", {})
        if "ben_gua" not in chart:
            return {"error": "archive 无盘面可归档（chart 节点未产出）"}
        from core.agent.memory import DivinationRecord

        citations = []
        for item in context.get("evidence", {}).get("results", []):
            c = item.get("citation", "")
            if c and c not in citations:
                citations.append(c)
        rid = self._archive.save(
            DivinationRecord(
                session_id=self._session_id or "skill",
                question=context.get("params", {}).get("question", ""),
                chart_dump=chart,
                answer=context.get("interpret", {}).get("answer", ""),
                citations=citations,
                guard_report=context.get("verify", {}).get("guard"),  # 阶段7 核验报告入档
            )
        )
        return {"archived_id": rid}


def _resolve_from(src, context: dict):
    """args_from 的值：${node.field} / ${params.x} 字符串引用 → 实际值。"""
    if isinstance(src, str) and src.startswith("${") and src.endswith("}"):
        key = src[2:-1].strip()
        node, _, field_path = key.partition(".")
        base = context.get(node)
        if base is None:
            raise KeyError(key)
        return base.get(field_path) if field_path else base
    return src


def _as_dict(raw: str) -> dict:
    """工具输出 JSON → dict（坏 JSON 收口为 error——不静默）。"""
    try:
        out = json.loads(raw)
        return out if isinstance(out, dict) else {"value": out}
    except json.JSONDecodeError:
        return {"error": f"工具输出非 JSON: {raw[:120]}"}


def run_skill_with_prompt(runner: SkillRunner, skill: SkillSpec, params: dict) -> SkillRunResult:
    """把 skill.prompt 塞进 context（node_prompt 读取）后执行。"""
    return runner.run(skill, params)
