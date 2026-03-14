"""Direct calendar API endpoints for testing and management."""

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_db
from src.models import User, UserRule, UserContact, UserPreference
from src.calendar.google_calendar import GoogleCalendarClient
from src.memory.manager import MemoryManager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/calendar", tags=["calendar"])


def _get_calendar_client(user: User) -> GoogleCalendarClient:
    if not user.google_access_token:
        raise HTTPException(status_code=401, detail="Google Calendar not connected")
    return GoogleCalendarClient(
        access_token=user.google_access_token,
        refresh_token=user.google_refresh_token,
    )


async def _get_user(user_id: int, db: AsyncSession) -> User:
    stmt = select(User).where(User.id == user_id)
    result = await db.execute(stmt)
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


# ── Calendar Events ────────────────────────────────────────────────────


@router.get("/events")
async def list_events(
    user_id: int,
    time_min: str | None = None,
    time_max: str | None = None,
    max_results: int = 20,
    db: AsyncSession = Depends(get_db),
):
    user = await _get_user(user_id, db)
    client = _get_calendar_client(user)
    return client.list_events(time_min=time_min, time_max=time_max, max_results=max_results)


class CreateEventRequest(BaseModel):
    user_id: int
    summary: str
    start_time: str
    end_time: str
    description: str = ""
    attendees: list[str] = []
    location: str = ""


@router.post("/events")
async def create_event(request: CreateEventRequest, db: AsyncSession = Depends(get_db)):
    user = await _get_user(request.user_id, db)
    client = _get_calendar_client(user)
    return client.create_event(
        summary=request.summary,
        start_time=request.start_time,
        end_time=request.end_time,
        description=request.description,
        attendees=request.attendees or None,
        location=request.location,
    )


@router.delete("/events/{event_id}")
async def delete_event(event_id: str, user_id: int, db: AsyncSession = Depends(get_db)):
    user = await _get_user(user_id, db)
    client = _get_calendar_client(user)
    return client.delete_event(event_id=event_id)


# ── Memory Management ──────────────────────────────────────────────────


class RuleRequest(BaseModel):
    user_id: int
    rule_text: str
    category: str = "scheduling"


@router.post("/rules")
async def add_rule(request: RuleRequest, db: AsyncSession = Depends(get_db)):
    mm = MemoryManager(db, request.user_id)
    rule = await mm.add_rule(request.rule_text, request.category)
    return {"id": rule.id, "rule_text": rule.rule_text, "category": rule.category}


@router.get("/rules")
async def get_rules(user_id: int, db: AsyncSession = Depends(get_db)):
    mm = MemoryManager(db, user_id)
    rules = await mm.get_rules()
    return [{"id": r.id, "rule_text": r.rule_text, "category": r.category} for r in rules]


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: int, user_id: int, db: AsyncSession = Depends(get_db)):
    mm = MemoryManager(db, user_id)
    deleted = await mm.delete_rule(rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Rule not found")
    return {"deleted": True}


class ContactRequest(BaseModel):
    user_id: int
    name: str
    email: str
    relationship_note: str = ""


@router.post("/contacts")
async def add_contact(request: ContactRequest, db: AsyncSession = Depends(get_db)):
    mm = MemoryManager(db, request.user_id)
    contact = await mm.add_contact(request.name, request.email, request.relationship_note)
    return {"id": contact.id, "name": contact.name, "email": contact.email}


@router.get("/contacts")
async def get_contacts(user_id: int, db: AsyncSession = Depends(get_db)):
    mm = MemoryManager(db, user_id)
    contacts = await mm.get_contacts()
    return [
        {"id": c.id, "name": c.name, "email": c.email, "relationship": c.relationship_note}
        for c in contacts
    ]


class PreferenceRequest(BaseModel):
    user_id: int
    key: str
    value: str


@router.post("/preferences")
async def set_preference(request: PreferenceRequest, db: AsyncSession = Depends(get_db)):
    mm = MemoryManager(db, request.user_id)
    pref = await mm.set_preference(request.key, request.value)
    return {"key": pref.key, "value": pref.value}


@router.get("/preferences")
async def get_preferences(user_id: int, db: AsyncSession = Depends(get_db)):
    mm = MemoryManager(db, user_id)
    prefs = await mm.get_all_preferences()
    return prefs


# ── Observability ──────────────────────────────────────────────────────


@router.get("/traces")
async def get_traces(user_id: int, limit: int = 50, db: AsyncSession = Depends(get_db)):
    """Get recent agent traces for observability."""
    from src.models import AgentTrace
    stmt = (
        select(AgentTrace)
        .where(AgentTrace.user_id == user_id)
        .order_by(AgentTrace.created_at.desc())
        .limit(limit)
    )
    result = await db.execute(stmt)
    traces = result.scalars().all()
    return [
        {
            "id": t.id,
            "action": t.action,
            "input_data": t.input_data,
            "output_data": t.output_data,
            "reasoning": t.reasoning,
            "error": t.error,
            "duration_ms": t.duration_ms,
            "created_at": t.created_at.isoformat(),
        }
        for t in traces
    ]
