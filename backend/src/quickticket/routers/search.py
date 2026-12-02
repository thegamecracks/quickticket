from fastapi import APIRouter, Response
from pydantic import BaseModel, HttpUrl

from quickticket.dependencies.search import SearchKeyDep, SearchSettingsDep

router = APIRouter(tags=["Search"])


class SearchConfigResponse(BaseModel):
    url: HttpUrl
    api_key: str


@router.get("/config")
async def get_search_config(
    search: SearchSettingsDep,
    api_key: SearchKeyDep,
    response: Response,
) -> SearchConfigResponse:
    """Get the Meilisearch configuration for clients."""
    response.headers["Cache-Control"] = "no-store"
    return SearchConfigResponse(url=search.public_url, api_key=api_key)
