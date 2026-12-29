"""MCP server：JSON-RPC 2.0 over stdio，零依赖手写（阶段7 · 模块2）。

设计文档：docs/模块设计/17-MCP与幻觉抑制与调优.md。
协议路线与参考项目（lingshu mcp_client.py）同款：不引 mcp SDK，spawn
子进程 + stdin/stdout 行分隔 JSON 通信——手写吃透 MCP 的本质：
它就是"工具约定的 JSON-RPC"（initialize → tools/list → tools/call）。

工具零复制：注册表（build_default_registry）直接复用，MCP server 只是
ToolRegistry 之上的**协议适配层**——工具逻辑永远在 core/。

协议结构（纯函数 handle_request 分离，进程壳只做 IO——测试不打真子进程）：
- request: {"jsonrpc":"2.0","id":N,"method":…,"params":…}
- response: {"jsonrpc":"2.0","id":N,"result":…} 或 {"error":{code,message}}
- notification（无 id）：静默跳过（initialized 等）

用法（MCP 客户端配置）：
    {"mcpServers": {"yishu": {"command": "uv", "args": ["run", "python",
     "scripts/mcp_server.py"], "cwd": "<repo 路径>"}}}
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # 仓库根可 import

PROTOCOL_VERSION = "2024-11-05"
JSONRPC_PARSE_ERROR = -32700
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


def handle_request(request: dict, registry) -> dict:
    """单条 JSON-RPC 请求 → 响应（协议核心，纯函数可单测）。

    notification（无 id）返回 None——调用方跳过不回。
    """
    req_id = request.get("id")
    method = request.get("method")
    params = request.get("params") or {}

    def reply(result=None, error=None) -> dict:
        out = {"jsonrpc": "2.0", "id": req_id}
        if error:
            out["error"] = error
        else:
            out["result"] = result
        return out

    # MCP 三步协议
    if method == "initialize":
        return reply(
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "yishu", "version": "0.1.0"},
            }
        )
    if method == "tools/list":
        return reply(
            {
                "tools": [
                    {
                        "name": spec.name,
                        "description": spec.description,
                        "inputSchema": spec.parameters,
                    }
                    for spec in registry.specs()
                ]
            }
        )
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if not name:
            return reply(error={"code": INVALID_PARAMS, "message": "缺工具名 name"})
        if name not in registry.names:
            return reply(error={"code": METHOD_NOT_FOUND, "message": f"未知工具: {name}，可用: {registry.names}"})
        result_text = registry.execute(name, args)  # 注册表内建 error 收口
        # MCP tool result 约定：content 数组（text 块）
        return reply({"content": [{"type": "text", "text": result_text}]})
    if req_id is None:
        return None  # 未知 notification：静默
    return reply(error={"code": METHOD_NOT_FOUND, "message": f"未知方法: {method}"})


def serve(registry, stream_in=None, stream_out=None) -> None:
    """进程壳：逐行读 JSON-RPC → handle_request → 回写（一行一条）。

    stdin/stdout 默认（真实 spawn 场景）；测试注入内存流。
    """
    stream_in = stream_in if stream_in is not None else sys.stdin
    stream_out = stream_out if stream_out is not None else sys.stdout
    for line in stream_in:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            stream_out.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": JSONRPC_PARSE_ERROR, "message": str(exc)}}, ensure_ascii=False) + "\n")
            stream_out.flush()
            continue
        if not isinstance(request, dict):
            continue
        response = handle_request(request, registry)
        if response is not None:  # notification 不回
            stream_out.write(json.dumps(response, ensure_ascii=False) + "\n")
            stream_out.flush()


def main() -> None:
    from core.agent.tools import build_default_registry
    from core.config import get_settings

    registry = build_default_registry(get_settings())
    serve(registry)


if __name__ == "__main__":
    main()
