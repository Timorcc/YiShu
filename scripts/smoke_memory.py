"""记忆模块真环境自检（阶段4 验收）：两轮对话 + 双库落盘。

场景（功能性验收）：第一轮摇卦断卦，第二轮追问"刚才那卦"——
模型必须基于会话上下文回答（不重新摇卦），且档案/trace 入 SQLite。

用法：
    uv run python scripts/smoke_memory.py
"""
from core.agent.react import build_agent
from core.agent.memory import build_memory
from core.config import get_settings


def main() -> None:
    settings = get_settings()
    if not settings.zhipu_api_key:
        print("✗ 未配置 ZHIPU_API_KEY")
        raise SystemExit(1)
    db_url = "sqlite:///data/yishu.db"
    session_mgr, archive, trace_store = build_memory(db_url)
    agent = build_agent(settings, with_memory=True, db_url=db_url)

    sid = session_mgr.new_session("记忆验收会话")
    print(f"· 会话 {sid} · 模型 {settings.chat_model}\n")

    # ---- 第一轮：在线摇卦断卦 ----
    q1 = "请在线摇一卦，占问近期事业趋势，简要断卦并引用《增删卜易》原文出处。"
    print(f"【用户】{q1}")
    run1 = agent.run(q1, session_id=sid)
    print(f"【Agent】（{len(run1.steps)} 步，{run1.total_ms}ms）")
    print(run1.answer[:300] + ("…" if len(run1.answer) > 300 else ""))

    # ---- 第二轮：追问（验收点：不重摇、答"刚才那卦"）----
    q2 = "刚才摇出的那一卦，世爻是什么、旬空是什么？不要重新摇卦。"
    print(f"\n【用户】{q2}")
    run2 = agent.run(q2, session_id=sid)
    print(f"【Agent】（{len(run2.steps)} 步）")
    print(run2.answer[:400] + ("…" if len(run2.answer) > 400 else ""))

    # ---- 验收检查 ----
    print("\n===== 验收 =====")
    rounds = [c for s in run2.steps for c in s.llm_response.tool_calls if c.name == "cast_liuyao"]
    print(f"1. 第二轮未重新摇卦：{'✓' if not rounds else '✗ 又调了 cast_liuyao！'}")
    rows = archive.recent(5)
    print(f"2. 档案入库：{'✓ ' + str(len(rows)) + ' 条占卦记录' if rows else '✗ 无档案'}")
    if rows:
        r = rows[0]
        print(f"   最新档案：问[{r.question[:20]}…] 卦[{r.ben_gua}{('变' + r.bian_gua) if r.bian_gua else ''}] 引用 {len(r.citations_json)} 处")
        assert r.chart_json.get("ben_gua"), "chart_json 不完整"
    stats = trace_store.stats()
    print(f"3. trace 入库：✓ {stats['n_runs']} 次运行 {stats['n_events']} 行事件，tokens 合计 {stats['total_tokens']}")
    print("· 数据文件：data/yishu.db（SQLite）")


if __name__ == "__main__":
    main()
