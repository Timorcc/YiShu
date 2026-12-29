"""语料数据契约测试：schema 即规范，先钉住再写管道。"""
import pytest
from pydantic import ValidationError

from core.corpus.models import ChunkStrategy, CorpusChunk, School, SectionRef


def make_chunk(**overrides):
    base = dict(
        chunk_id="zengshanbuyi-0201-003-01",
        text="财爻持世，求财易得。",
        strategy=ChunkStrategy.CHAPTER,
        section=SectionRef(book="增删卜易", chapter="用神分类", section="求财", para_no=3),
        category="求财",
    )
    base.update(overrides)
    return CorpusChunk(**base)


def test_metadata_roundtrip():
    chunk = make_chunk(school=School.LIUYAO, is_case=True, is_annotation=False)
    assert chunk.school is School.LIUYAO
    assert chunk.is_case is True
    assert chunk.section.section == "求财"
    assert chunk.strategy is ChunkStrategy.CHAPTER


def test_defaults():
    chunk = make_chunk()
    assert chunk.school is School.GENERAL  # 未标注派别时默认通论
    assert chunk.is_case is False
    assert chunk.is_annotation is False


def test_blank_chunk_id_rejected():
    with pytest.raises(ValidationError):
        make_chunk(chunk_id="   ")


def test_empty_text_rejected():
    with pytest.raises(ValidationError):
        make_chunk(text="")


def test_invalid_school_rejected():
    with pytest.raises(ValidationError):
        make_chunk(school="塔罗牌")  # type: ignore[arg-type]
