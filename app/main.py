import secrets
import time

from fastapi import Depends, FastAPI, Header, HTTPException
from sqlalchemy.orm import Session

from app import osm
from app.config import get_settings
from app.db import add_new_leads, get_session
from app.models import CityDiscoverResult, DiscoverResult

PAUSE_BETWEEN_CITIES = 2

app = FastAPI(title="LeadPilot")


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    if not x_api_key or not secrets.compare_digest(x_api_key, get_settings().api_token):
        raise HTTPException(status_code=401, detail="Invalid API key")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/discover", dependencies=[Depends(require_api_key)])
def discover(session: Session = Depends(get_session)) -> DiscoverResult:
    results = []
    total_added = 0
    for index, city in enumerate(get_settings().city_list):
        if index:
            time.sleep(PAUSE_BETWEEN_CITIES)
        result = CityDiscoverResult(city=city)
        try:
            salons, result.with_website, result.skipped_not_site = osm.fetch_salons(city)
            result.added, result.duplicates = add_new_leads(session, salons)
            session.commit()
        except osm.OverpassError as exc:
            session.rollback()
            result.error = str(exc)
        results.append(result)
        total_added += result.added
    return DiscoverResult(added=total_added, cities=results)
