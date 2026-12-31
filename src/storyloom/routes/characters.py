"""Character-profile endpoints, including LLM extraction from saved articles."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from storyloom.providers.llm.registry import create_llm
from storyloom.services.articles import ArticleService
from storyloom.services.characters import CharacterService, article_text, extract_characters

router = APIRouter(prefix="/api/characters", tags=["characters"])


class CharacterInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    aliases: str = Field(default="", max_length=300)
    role: str = Field(default="", max_length=200)
    age: str = Field(default="", max_length=100)
    gender: str = Field(default="", max_length=100)
    summary: str = Field(default="", max_length=8000)
    appearance: str = Field(default="", max_length=8000)
    outfit: str = Field(default="", max_length=8000)
    personality: str = Field(default="", max_length=8000)
    background: str = Field(default="", max_length=8000)
    relationships: str = Field(default="", max_length=8000)
    voice: str = Field(default="", max_length=4000)
    catchphrases: str = Field(default="", max_length=4000)
    notes: str = Field(default="", max_length=4000)
    article_id: int | None = None
    source: str | None = Field(default=None, pattern="^(manual|ai)$")


class CharacterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    aliases: str | None = Field(default=None, max_length=300)
    role: str | None = Field(default=None, max_length=200)
    age: str | None = Field(default=None, max_length=100)
    gender: str | None = Field(default=None, max_length=100)
    summary: str | None = Field(default=None, max_length=8000)
    appearance: str | None = Field(default=None, max_length=8000)
    outfit: str | None = Field(default=None, max_length=8000)
    personality: str | None = Field(default=None, max_length=8000)
    background: str | None = Field(default=None, max_length=8000)
    relationships: str | None = Field(default=None, max_length=8000)
    voice: str | None = Field(default=None, max_length=4000)
    catchphrases: str | None = Field(default=None, max_length=4000)
    notes: str | None = Field(default=None, max_length=4000)
    article_id: int | None = None
    source: str | None = Field(default=None, pattern="^(manual|ai)$")


class ExtractInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article_id: int | None = None
    text: str | None = Field(default=None, max_length=500_000)


class ExtractBatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article_ids: list[int] | None = None


class RelationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: int
    target_id: int
    label: str = Field(min_length=1, max_length=60)
    detail: str = Field(default="", max_length=500)


class RelationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=60)
    detail: str | None = Field(default=None, max_length=500)


class OrganizeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    use_web: bool = True


class MergeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keep_id: int
    merge_ids: list[int] = Field(default_factory=list)


def service(request: Request) -> CharacterService:
    return CharacterService(request.app.state.database)


@router.get("")
def characters(request: Request, q: str = "") -> dict:
    return {"items": service(request).list(q[:200])}


@router.post("", status_code=201)
def create_character(payload: CharacterInput, request: Request) -> dict:
    try:
        return service(request).create(payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/extract", status_code=201)
async def extract(payload: ExtractInput, request: Request) -> dict:
    content = (payload.text or "").strip()
    if payload.article_id is not None:
        article = ArticleService(request.app.state.database).get(payload.article_id)
        if not article:
            raise HTTPException(status_code=404, detail="Article not found.")
        content = article_text(article)
    if not content:
        raise HTTPException(
            status_code=422, detail="Provide an article id or some text to analyze."
        )
    provider = create_llm(request.app.state.config.llm)
    try:
        items = await extract_characters(provider, content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    saved = service(request).import_extracted(items, payload.article_id)
    return {"items": saved}


@router.post("/extract-batch")
async def extract_batch(payload: ExtractBatchInput, request: Request) -> dict:
    articles_service = ArticleService(request.app.state.database)
    if payload.article_ids is None:
        article_ids = [int(item["id"]) for item in articles_service.list()]
    else:
        article_ids = list(dict.fromkeys(payload.article_ids))
        if not article_ids:
            raise HTTPException(status_code=422, detail="Select at least one article.")
    if not article_ids:
        raise HTTPException(status_code=422, detail="No articles are available.")
    articles: list[dict] = []
    missing: list[int] = []
    for article_id in article_ids:
        article = articles_service.get(article_id)
        if article is None:
            missing.append(article_id)
        else:
            articles.append(article)
    provider = create_llm(request.app.state.config.llm)
    result = await service(request).extract_articles(provider, articles)
    if missing:
        result["missing"] = missing
    return result


@router.get("/network")
def network(request: Request) -> dict:
    return service(request).network()


@router.get("/relations")
def list_relations(request: Request) -> dict:
    return {"items": service(request).list_relations()}


@router.post("/relations", status_code=201)
def create_relation(payload: RelationInput, request: Request) -> dict:
    try:
        return service(request).create_relation(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/relations/extract")
async def extract_relations(request: Request) -> dict:
    provider = create_llm(request.app.state.config.llm)
    try:
        return await service(request).extract_relations(provider)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch("/relations/{relation_id}")
def update_relation(relation_id: int, payload: RelationUpdate, request: Request) -> dict:
    try:
        relation = service(request).update_relation(
            relation_id, payload.model_dump(exclude_none=True, exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not relation:
        raise HTTPException(status_code=404, detail="Relationship not found.")
    return relation


@router.delete("/relations/{relation_id}", status_code=204)
def delete_relation(relation_id: int, request: Request) -> None:
    if not service(request).delete_relation(relation_id):
        raise HTTPException(status_code=404, detail="Relationship not found.")


@router.post("/organize")
async def organize(payload: OrganizeInput, request: Request) -> dict:
    provider = create_llm(request.app.state.config.llm)
    try:
        return await service(request).organize_characters(provider, use_web=payload.use_web)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/merge")
def merge_characters(payload: MergeInput, request: Request) -> dict:
    try:
        return service(request).merge(payload.keep_id, payload.merge_ids)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{character_id}")
def get_character(character_id: int, request: Request) -> dict:
    character = service(request).get(character_id)
    if not character:
        raise HTTPException(status_code=404, detail="Character not found.")
    return character


@router.patch("/{character_id}")
def update_character(character_id: int, payload: CharacterUpdate, request: Request) -> dict:
    try:
        character = service(request).update(
            character_id, payload.model_dump(exclude_none=True, exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not character:
        raise HTTPException(status_code=404, detail="Character not found.")
    return character


@router.delete("/{character_id}", status_code=204)
def delete_character(character_id: int, request: Request) -> None:
    if not service(request).delete(character_id):
        raise HTTPException(status_code=404, detail="Character not found.")
