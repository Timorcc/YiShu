"""Skill 定义加载：YAML → SkillSpec（阶段5）。

设计文档：docs/模块设计/15-Skill与DAG编排.md。
Skill 的两层形态（用户 prompt 资产的架构化）：
- DAG 层（本文件加载的 nodes）：确定性流程——"做什么"，可测试可重跑；
- prompt 层（prompt_file 引用的 md）：方法论——"怎么想"，可独立迭代。
"""

from dataclasses import dataclass, field
from pathlib import Path

import yaml

SKILLS_DIR = Path(__file__).parent / "skills"  # core/agent/skills/（yaml+md 同居）


@dataclass
class NodeSpec:
    """DAG 节点。tool 节点确定性执行；llm 节点注入方法论 prompt。"""

    name: str
    tool: str | None = None  # 注册表工具名；llm 节点为 None
    llm: bool = False
    args: dict = field(default_factory=dict)  # 静态参数（支持 ${var}）
    args_from: dict = field(default_factory=dict)  # 从上游节点/入参取值（支持 ${node.field}）
    depends: list[str] = field(default_factory=list)
    prompt_file: str | None = None


@dataclass
class SkillSpec:
    """一个可编排的技能。"""

    name: str
    description: str = ""
    params: dict = field(default_factory=dict)
    nodes: dict[str, NodeSpec] = field(default_factory=dict)
    prompt: str = ""  # llm 节点的方法论 prompt（加载时读入）

    def topological_order(self) -> list[list[str]]:
        """拓扑分层（Kahn）：每层内节点可并行执行。

        环检测：若存在节点永远无法入层 → 依赖有环，抛 ValueError。
        分层而非全序——执行器按层推进，层内并发。
        """
        remaining = dict(self.nodes)
        done: set[str] = set()
        layers: list[list[str]] = []
        while remaining:
            ready = sorted(n for n, spec in remaining.items() if set(spec.depends) <= done)
            if not ready:
                raise ValueError(f"Skill {self.name} 依赖存在环：{sorted(remaining)}")
            layers.append(ready)
            for n in ready:
                done.add(n)
                del remaining[n]
        return layers


def load_skill(yaml_path: Path | str) -> SkillSpec:
    """YAML → SkillSpec。prompt_file 相对 SKILLS_DIR 解析，加载时读入。"""
    path = Path(yaml_path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not raw or "name" not in raw or "nodes" not in raw:
        raise ValueError(f"Skill YAML 缺必需段 name/nodes: {path}")
    nodes: dict[str, NodeSpec] = {}
    for name, spec in raw["nodes"].items():
        declared = set(spec or {})
        unknown = declared - {"tool", "llm", "args", "args_from", "depends", "prompt_file"}
        if unknown:
            raise ValueError(f"节点 {name} 有未支持字段: {sorted(unknown)}")
        node = NodeSpec(
            name=name,
            tool=spec.get("tool"),
            llm=bool(spec.get("llm", False)),
            args=dict(spec.get("args") or {}),
            args_from=dict(spec.get("args_from") or {}),
            depends=list(spec.get("depends") or []),
            prompt_file=spec.get("prompt_file"),
        )
        if not node.llm and not node.tool:
            raise ValueError(f"节点 {name} 必须是 tool 或 llm 节点")
        if node.llm and not node.prompt_file:
            raise ValueError(f"llm 节点 {name} 缺 prompt_file")
        nodes[name] = node
    skill = SkillSpec(
        name=raw["name"],
        description=raw.get("description", ""),
        params=raw.get("params") or {},
        nodes=nodes,
    )
    # prompt 文件（llm 节点唯一——本项目 v1 一技能一推理节点）
    llm_nodes = [n for n in nodes.values() if n.llm]
    if llm_nodes:
        prompt_path = SKILLS_DIR / llm_nodes[0].prompt_file
        skill.prompt = prompt_path.read_text(encoding="utf-8")
    _validate_params(skill)
    return skill


def _validate_params(skill: SkillSpec) -> None:
    """入参校验：required 必须由调用方提供（编排时检查），类型声明合法。"""
    for pname, pdef in skill.params.items():
        if pdef.get("type") not in ("string", "array", "integer", "boolean"):
            raise ValueError(f"Skill {skill.name} 参数 {pname} 类型非法: {pdef.get('type')}")


def load_builtin_skills() -> list[SkillSpec]:
    """内置技能目录（core/agent/skills/*.yaml）。"""
    return [load_skill(p) for p in sorted(SKILLS_DIR.glob("*.yaml"))]


class SkillRouter:
    """入口路由 v1：关键词规则（不引意图分类——匹配不准时调用方可显式指定）。"""

    def __init__(self, skills: list[SkillSpec]) -> None:
        self._skills = {s.name: s for s in skills}
        # v1 路由规则：断卦意图词
        self._rules: list[tuple[SkillSpec, tuple[str, ...]]] = [
            (s, ("摇卦", "起卦", "断卦", "占问", "占一卦", "问卦", "六爻")) for s in skills if s.name == "liuyao_duan"
        ]

    def get(self, name: str) -> SkillSpec:
        if name not in self._skills:
            raise ValueError(f"未知技能: {name}，可用: {sorted(self._skills)}")
        return self._skills[name]

    def match(self, question: str) -> SkillSpec | None:
        """命中第一个规则技能；未命中 → None（调用方回落 ReAct）。"""
        for skill, keywords in self._rules:
            if any(kw in question for kw in keywords):
                return skill
        return None
