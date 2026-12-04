import secrets
import time

from fastapi import Depends, FastAPI, Header, HTTPException
from sqlalchemy.orm import Session

from app import ai, osm, site_check
from app.config import get_settings
from app.db import (
    LeadStatus,
    add_new_leads,
    apply_qualification,
    apply_site_check,
    count_by_status,
    get_session,
    leads_to_check,
    leads_to_qualify,
)
from app.models import CheckSitesResult, CityDiscoverResult, DiscoverResult, QualifyResult

PAUSE_BETWEEN_CITIES = 2
PAUSE_BETWEEN_SITES = 1
PAUSE_BETWEEN_AI_CALLS = 4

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


@app.post("/check-sites", dependencies=[Depends(require_api_key)])
def check_sites(session: Session = Depends(get_session)) -> CheckSitesResult:
    result = CheckSitesResult()
    leads = leads_to_check(session, get_settings().check_batch_size)
    with site_check.make_client() as client:
        for index, lead in enumerate(leads):
            if index:
                time.sleep(PAUSE_BETWEEN_SITES)
            try:
                check = site_check.check_site(client, lead.website, lead.domain)
                apply_site_check(lead, check, site_check.build_notes(check))
            except Exception as exc:
                lead.status = LeadStatus.ERROR
                lead.error = f"{exc.__class__.__name__}: {exc}"[:500]
            session.commit()
            result.checked += 1
            if lead.status == LeadStatus.CHECKED:
                result.passed += 1
            elif lead.status == LeadStatus.NOT_FIT:
                result.not_fit += 1
            elif lead.status == LeadStatus.NO_CONTACT:
                result.no_contact += 1
            else:
                result.errors += 1
    result.remaining = count_by_status(session, LeadStatus.FOUND)
    return result


@app.post("/qualify", dependencies=[Depends(require_api_key)])
def qualify(session: Session = Depends(get_session)) -> QualifyResult:
    settings = get_settings()
    result = QualifyResult()
    leads = leads_to_qualify(session, settings.qualify_daily_limit)
    for index, lead in enumerate(leads):
        if index:
            time.sleep(PAUSE_BETWEEN_AI_CALLS)
        try:
            answer = ai.qualify_lead(lead)
        except ai.AiRateLimited as exc:
            result.stopped = str(exc)
            break
        except Exception as exc:
            lead.status = LeadStatus.ERROR
            lead.error = f"{exc.__class__.__name__}: {exc}"[:500]
        else:
            apply_qualification(lead, answer, settings.score_threshold, settings.signature)
        session.commit()
        result.processed += 1
        if lead.status == LeadStatus.QUALIFIED:
            result.qualified += 1
        elif lead.status == LeadStatus.NOT_FIT:
            result.not_fit += 1
        else:
            result.errors += 1
    result.remaining = count_by_status(session, LeadStatus.CHECKED)
    return result
