import secrets
import time
from datetime import UTC, datetime

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app import ai, osm, site_check, telegram
from app.config import get_settings
from app.db import (
    MANUAL_STATUSES,
    QUALIFIED_STATUSES,
    Lead,
    LeadStatus,
    add_new_leads,
    apply_qualification,
    apply_site_check,
    city_stats,
    count_by_status,
    count_new_for_digest,
    funnel_counts,
    get_session,
    leads_for_digest,
    leads_to_check,
    leads_to_qualify,
    list_leads,
    mark_digest_sent,
    status_counts,
)
from app.models import (
    CheckSitesResult,
    CityDiscoverResult,
    DigestResult,
    DiscoverResult,
    Funnel,
    LeadList,
    LeadOut,
    LeadUpdate,
    QualifyResult,
    Stats,
)

PAUSE_BETWEEN_CITIES = 2
PAUSE_BETWEEN_SITES = 1
PAUSE_BETWEEN_AI_CALLS = 4
PAUSE_BETWEEN_MESSAGES = 1
DIGEST_LIMIT = 10

app = FastAPI(title="LeadPilot")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().dashboard_origin],
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["X-API-Key", "Content-Type"],
)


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
        except ai.AiUnavailable as exc:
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


@app.post("/digest", dependencies=[Depends(require_api_key)])
def digest(session: Session = Depends(get_session)) -> DigestResult:
    new_leads = count_new_for_digest(session)
    result = DigestResult(new_leads=new_leads, sent=0)
    try:
        telegram.send_message(telegram.format_summary(funnel_counts(session), new_leads, datetime.now(UTC)))
        for lead in leads_for_digest(session, DIGEST_LIMIT):
            time.sleep(PAUSE_BETWEEN_MESSAGES)
            telegram.send_message(telegram.format_lead(lead))
            mark_digest_sent(lead)
            session.commit()
            result.sent += 1
    except telegram.TelegramError as exc:
        raise HTTPException(status_code=502, detail=f"Telegram: {exc}") from exc
    return result


@app.get("/leads", dependencies=[Depends(require_api_key)])
def get_leads(
    status: LeadStatus | None = None,
    city: str | None = None,
    min_score: int | None = Query(default=None, ge=0, le=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> LeadList:
    leads, total = list_leads(session, status, city, min_score, limit, offset)
    items = []
    for lead in leads:
        items.append(LeadOut.model_validate(lead))
    return LeadList(total=total, items=items)


def find_lead(session: Session, lead_id: int) -> Lead:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


@app.get("/leads/{lead_id}", dependencies=[Depends(require_api_key)])
def get_lead(lead_id: int, session: Session = Depends(get_session)) -> LeadOut:
    return LeadOut.model_validate(find_lead(session, lead_id))


@app.patch("/leads/{lead_id}", dependencies=[Depends(require_api_key)])
def update_lead(lead_id: int, update: LeadUpdate, session: Session = Depends(get_session)) -> LeadOut:
    lead = find_lead(session, lead_id)
    if lead.status not in QUALIFIED_STATUSES:
        raise HTTPException(status_code=409, detail="Статус можна змінити лише для кваліфікованого ліда")
    if update.status not in MANUAL_STATUSES:
        raise HTTPException(status_code=422, detail="Цей статус ставить лише система")
    lead.status = update.status
    session.commit()
    return LeadOut.model_validate(lead)


@app.get("/stats", dependencies=[Depends(require_api_key)])
def stats(session: Session = Depends(get_session)) -> Stats:
    return Stats(
        funnel=Funnel(**funnel_counts(session)),
        by_status=status_counts(session),
        by_city=city_stats(session),
    )
