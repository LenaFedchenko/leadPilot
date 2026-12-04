import enum
from collections.abc import Iterator
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Enum, Integer, String, Text, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.config import get_settings
from app.models import OsmSalon, QualifyAnswer, SiteCheck

CONTACT_FIELDS = ("email", "phone", "instagram", "telegram", "viber")


class LeadStatus(str, enum.Enum):
    FOUND = "Знайдено"
    CHECKED = "Перевірено"
    NO_CONTACT = "Немає контакту"
    NOT_FIT = "Не підходить"
    QUALIFIED = "Кваліфіковано"
    ERROR = "Помилка"
    CONTACTED = "Зв'язалися"
    INTERESTED = "Цікаво"
    REJECTED = "Відмова"


def status_values(statuses: type[LeadStatus]) -> list[str]:
    values = []
    for status in statuses:
        values.append(status.value)
    return values


class Base(DeclarativeBase):
    pass


class Lead(Base):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    osm_id: Mapped[str] = mapped_column(String(32), unique=True)
    city: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str | None] = mapped_column(String(255))
    address: Mapped[str | None] = mapped_column(String(500))
    website: Mapped[str | None] = mapped_column(String(500))
    domain: Mapped[str | None] = mapped_column(String(255), unique=True)
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(64))
    instagram: Mapped[str | None] = mapped_column(String(255))
    telegram: Mapped[str | None] = mapped_column(String(255))
    viber: Mapped[str | None] = mapped_column(String(255))
    has_online_booking: Mapped[bool | None] = mapped_column(Boolean)
    has_chat: Mapped[bool | None] = mapped_column(Boolean)
    site_notes: Mapped[str | None] = mapped_column(Text)
    score: Mapped[int | None] = mapped_column(Integer)
    score_reason: Mapped[str | None] = mapped_column(Text)
    message_draft: Mapped[str | None] = mapped_column(Text)
    status: Mapped[LeadStatus] = mapped_column(
        Enum(
            LeadStatus,
            name="lead_status",
            native_enum=False,
            length=32,
            values_callable=status_values,
        ),
        default=LeadStatus.FOUND,
        index=True,
    )
    found_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    qualified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    error: Mapped[str | None] = mapped_column(Text)


engine = create_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def add_new_leads(session: Session, salons: list[OsmSalon]) -> tuple[int, int]:
    if not salons:
        return 0, 0
    osm_ids = []
    domains = []
    for salon in salons:
        osm_ids.append(salon.osm_id)
        domains.append(salon.domain)
    seen_ids = set(session.scalars(select(Lead.osm_id).where(Lead.osm_id.in_(osm_ids))))
    seen_domains = set(session.scalars(select(Lead.domain).where(Lead.domain.in_(domains))))
    added = duplicates = 0
    for salon in salons:
        if salon.osm_id in seen_ids or salon.domain in seen_domains:
            duplicates += 1
            continue
        session.add(Lead(**salon.model_dump(), status=LeadStatus.FOUND))
        seen_ids.add(salon.osm_id)
        seen_domains.add(salon.domain)
        added += 1
    session.flush()
    return added, duplicates


def leads_to_check(session: Session, limit: int) -> list[Lead]:
    query = select(Lead).where(Lead.status == LeadStatus.FOUND).order_by(Lead.id).limit(limit)
    return list(session.scalars(query))


def count_by_status(session: Session, status: LeadStatus) -> int:
    query = select(func.count()).select_from(Lead).where(Lead.status == status)
    return session.scalar(query)


def apply_site_check(lead: Lead, check: SiteCheck, notes: str) -> None:
    lead.site_notes = notes
    if not check.reachable:
        lead.status = LeadStatus.NO_CONTACT
        return
    lead.has_online_booking = len(check.booking) > 0
    lead.has_chat = len(check.chat) > 0
    for field in CONTACT_FIELDS:
        found = getattr(check, field)
        if found and not getattr(lead, field):
            setattr(lead, field, found)
    if check.booking:
        lead.status = LeadStatus.NOT_FIT
        lead.score_reason = "На сайті вже є онлайн-запис: " + ", ".join(check.booking)
    else:
        lead.status = LeadStatus.CHECKED


def leads_to_qualify(session: Session, limit: int) -> list[Lead]:
    query = select(Lead).where(Lead.status == LeadStatus.CHECKED).order_by(Lead.id).limit(limit)
    return list(session.scalars(query))


def apply_qualification(lead: Lead, answer: QualifyAnswer, threshold: int, signature: str) -> None:
    lead.score = answer.score
    lead.score_reason = answer.reason
    if answer.score < threshold:
        lead.status = LeadStatus.NOT_FIT
        return
    message = answer.message
    if signature:
        message = message + "\n\n" + signature
    lead.message_draft = message
    lead.status = LeadStatus.QUALIFIED
    lead.qualified_at = datetime.now(UTC)
