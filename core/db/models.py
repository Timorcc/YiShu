"""记忆存储 ORM：SQLite 起步，SQLAlchemy 写法随时平移 Postgres（阶段4）。

设计文档：docs/模块设计/14-记忆memory.md。
三张表：
- sessions        会话（短期记忆的锚 + 长期档案的归属）
- divinations     占卦档案（长期记忆主体：问/摇/断/引用——复盘地基）
- trace_events    Agent 留痕入库（阶段3 JSONL 的结构化平移，字段一一对应）

"可平移"的兑现：全部用 ORM 声明（无裸 SQL 方言），换 Postgres 只改
连接串（sqlite:///→postgresql+psycopg://）。
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class SessionRow(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    # 会话消息（短期记忆持久化）：JSON 数组 [{role, content, tool_calls?, tool_call_id?}]
    messages_json: Mapped[list] = mapped_column(JSON, default=list)


class DivinationRow(Base):
    __tablename__ = "divinations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(32), index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    ben_gua: Mapped[str] = mapped_column(String(32), index=True)
    bian_gua: Mapped[str | None] = mapped_column(String(32), nullable=True)
    palace: Mapped[str] = mapped_column(String(32), default="")
    day_ganzhi: Mapped[str | None] = mapped_column(String(8), nullable=True)
    month: Mapped[str | None] = mapped_column(String(8), nullable=True)
    chart_json: Mapped[dict] = mapped_column(JSON)  # 完整 HexagramChart.model_dump()
    answer: Mapped[str] = mapped_column(Text, default="")
    citations_json: Mapped[list] = mapped_column(JSON, default=list)  # 引用出处列表（红线审计）
    citations_verified: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 阶段7 引用核验报告（GuardReport.to_json）
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class TraceEventRow(Base):
    __tablename__ = "trace_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(16), index=True)
    step: Mapped[int] = mapped_column(Integer, default=0)
    type: Mapped[str] = mapped_column(String(24))  # llm_response / tool_execution / run_summary
    payload_json: Mapped[dict] = mapped_column(JSON)
    ts: Mapped[str] = mapped_column(String(24))  # ISO 字符串（与 JSONL 平移一致）


def build_engine(db_url: str = "sqlite:///data/yishu.db"):
    """默认 SQLite 落盘；测试用 sqlite:///:memory:（离线且不污染磁盘）。

    换 Postgres 只改 db_url（postgresql+psycopg://…）——ORM 全兼容。
    """
    from pathlib import Path

    if db_url.startswith("sqlite:///") and ":memory:" not in db_url:
        Path(db_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(db_url, echo=False)
    Base.metadata.create_all(engine)
    return engine


def build_session_factory(engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False)
