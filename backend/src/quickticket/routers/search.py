from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, HttpUrl

from quickticket.dependencies.state import SettingsDep

router = APIRouter(tags=["Search"])


class SearchConfigResponse(BaseModel):
    url: HttpUrl
    api_key: str


@router.get("/config")
async def get_search_config(
    settings: SettingsDep,
    response: Response,
) -> SearchConfigResponse:
    """Get the Typesense configuration for clients."""
    if settings.search is None:
        raise HTTPException(404, "Search is not configured")

    response.headers["Cache-Control"] = "no-store"
    return SearchConfigResponse(
        url=settings.search.public_url,
        api_key=settings.search.api_key.get_secret_value(),
    )
