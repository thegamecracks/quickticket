"""Routes exposing the Meilisearch configuration to clients.

The frontend queries Meilisearch directly, so it needs the public URL and a
search-only key. This router hands both out without exposing the master key.

"""

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, HttpUrl, PlainSerializer

from quickticket.dependencies.http_cache import CacheControlDep
from quickticket.dependencies.search import SearchKeyDep, SearchSettingsDep

router = APIRouter(tags=["Search"])

# Strip trailing slash for frontend convenience
type BareHttpUrl = Annotated[
    HttpUrl,
    PlainSerializer(lambda url: str(url).rstrip("/"), return_type=str),
]


class SearchConfigResponse(BaseModel):
    url: BareHttpUrl
    api_key: str


@router.get("/config")
async def get_search_config(
    search: SearchSettingsDep,
    api_key: SearchKeyDep,
    cache: CacheControlDep,
) -> SearchConfigResponse:
    """Get the Meilisearch configuration for clients."""
    cache.no_store()
    return SearchConfigResponse(url=search.public_url, api_key=api_key)
