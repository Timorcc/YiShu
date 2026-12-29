"""search 路由：检索 demo（阶段1 门面的 HTTP 直达）。"""

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.deps import AppDeps
from app.deps import Deps

router = APIRouter()


class SearchHit(BaseModel):
    citation: str
    text: str
    similarity: float
    is_case: bool


class SearchResponse(BaseModel):
    query: str
    mode: str
    results: list[SearchHit]


@router.get("/search", response_model=SearchResponse)
def search(
    q: str = Query(min_length=1, max_length=200),
    mode: str = Query(default="hybrid", pattern="^(vector|bm25|hybrid)$"),
    k: int = Query(default=5, ge=1, le=20),
    category: str | None = Query(default=None),
    is_case: bool | None = Query(default=None),
    deps: AppDeps = Deps,
) -> SearchResponse:
    where: dict = {}
    if category:
        where["category"] = category
    if is_case is not None:
        where["is_case"] = is_case
    results = deps.retriever.search(q, k=k, where=where or None, mode=mode)
    return SearchResponse(
        query=q,
        mode=mode,
        results=[
            SearchHit(
                citation=rc.citation,
                text=rc.hit.text,
                similarity=rc.hit.similarity,
                is_case=rc.hit.metadata.get("is_case", False),
            )
            for rc in results
        ],
    )
