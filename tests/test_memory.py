"""Unit tests for the memory module."""

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from src.database import Base
from src.models import User
from src.memory.manager import MemoryManager
from src.memory.retrieval import build_user_context


@pytest_asyncio.fixture
async def db_session():
    """Create a fresh in-memory database for each test."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        # Create test user
        user = User(email="test@example.com", name="Test User", timezone="America/New_York")
        session.add(user)
        await session.commit()
        await session.refresh(user)
        yield session, user.id

    await engine.dispose()


@pytest.mark.asyncio
async def test_add_and_get_rules(db_session):
    session, user_id = db_session
    mm = MemoryManager(session, user_id)

    rule = await mm.add_rule("No meetings before 10 AM", "scheduling")
    assert rule.rule_text == "No meetings before 10 AM"
    assert rule.category == "scheduling"

    rules = await mm.get_rules()
    assert len(rules) == 1
    assert rules[0].rule_text == "No meetings before 10 AM"


@pytest.mark.asyncio
async def test_get_rules_by_category(db_session):
    session, user_id = db_session
    mm = MemoryManager(session, user_id)

    await mm.add_rule("No meetings before 10 AM", "scheduling")
    await mm.add_rule("CEO meetings take priority", "priority")

    scheduling_rules = await mm.get_rules(category="scheduling")
    assert len(scheduling_rules) == 1

    all_rules = await mm.get_rules()
    assert len(all_rules) == 2


@pytest.mark.asyncio
async def test_delete_rule(db_session):
    session, user_id = db_session
    mm = MemoryManager(session, user_id)

    rule = await mm.add_rule("No meetings before 10 AM")
    deleted = await mm.delete_rule(rule.id)
    assert deleted is True

    rules = await mm.get_rules()
    assert len(rules) == 0


@pytest.mark.asyncio
async def test_add_and_find_contact(db_session):
    session, user_id = db_session
    mm = MemoryManager(session, user_id)

    await mm.add_contact("Alex Chen", "alex@company.com", "engineering manager")

    contact = await mm.find_contact_by_name("Alex")
    assert contact is not None
    assert contact.email == "alex@company.com"

    # Case insensitive
    contact2 = await mm.find_contact_by_name("alex")
    assert contact2 is not None


@pytest.mark.asyncio
async def test_find_contact_not_found(db_session):
    session, user_id = db_session
    mm = MemoryManager(session, user_id)

    contact = await mm.find_contact_by_name("Nobody")
    assert contact is None


@pytest.mark.asyncio
async def test_set_and_get_preference(db_session):
    session, user_id = db_session
    mm = MemoryManager(session, user_id)

    await mm.set_preference("default_meeting_duration", "30 minutes")
    value = await mm.get_preference("default_meeting_duration")
    assert value == "30 minutes"


@pytest.mark.asyncio
async def test_preference_upsert(db_session):
    session, user_id = db_session
    mm = MemoryManager(session, user_id)

    await mm.set_preference("default_meeting_duration", "30 minutes")
    await mm.set_preference("default_meeting_duration", "45 minutes")

    value = await mm.get_preference("default_meeting_duration")
    assert value == "45 minutes"

    prefs = await mm.get_all_preferences()
    assert len(prefs) == 1


@pytest.mark.asyncio
async def test_build_user_context(db_session):
    session, user_id = db_session
    mm = MemoryManager(session, user_id)

    await mm.add_rule("No meetings before 10 AM", "scheduling")
    await mm.add_contact("Alex Chen", "alex@company.com", "manager")
    await mm.set_preference("default_meeting_duration", "30 minutes")

    context = await build_user_context(session, user_id)

    assert "Test User" in context
    assert "No meetings before 10 AM" in context
    assert "Alex Chen" in context
    assert "alex@company.com" in context
    assert "default_meeting_duration" in context
