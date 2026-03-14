"""Evaluation runner: executes test scenarios against the agent with a mock calendar."""

import asyncio
import json
import time
import logging
import sys
import os

# Add project root to path and ensure .env is loaded from there
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(PROJECT_ROOT, ".env"), override=True)

# Clear the lru_cache on get_settings so it picks up the .env values
from src.config import get_settings
get_settings.cache_clear()

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import select

from src.database import Base
from src.models import User, UserRule, UserContact, UserPreference
from src.agent.engine import CalendarAgent
from src.agent.rule_engine import extract_structured_params
from src.memory.manager import MemoryManager
from evals.scenarios import SCENARIOS, EvalScenario
from evals.scorer import score_scenario, generate_report, EvalResult

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("evals")


class MockGoogleCalendarClient:
    """Mock calendar client for evaluation — simulates Google Calendar API responses."""

    def __init__(self):
        self._events = [
            {
                "id": "evt_001",
                "summary": "Team Standup",
                "description": "Daily sync",
                "start": "2025-03-17T09:30:00Z",
                "end": "2025-03-17T10:00:00Z",
                "location": "",
                "attendees": [{"email": "alex.chen@company.com", "status": "accepted"}],
                "status": "confirmed",
                "html_link": "",
            },
            {
                "id": "evt_002",
                "summary": "Product Review",
                "description": "Weekly product review",
                "start": "2025-03-17T14:00:00Z",
                "end": "2025-03-17T15:00:00Z",
                "location": "Conference Room B",
                "attendees": [],
                "status": "confirmed",
                "html_link": "",
            },
            {
                "id": "evt_003",
                "summary": "1:1 with Manager",
                "description": "",
                "start": "2025-03-18T11:00:00Z",
                "end": "2025-03-18T11:30:00Z",
                "location": "",
                "attendees": [{"email": "alex.chen@company.com", "status": "accepted"}],
                "status": "confirmed",
                "html_link": "",
            },
        ]

    def list_events(self, time_min=None, time_max=None, max_results=20, calendar_id="primary"):
        return {"events": self._events[:max_results], "count": min(len(self._events), max_results)}

    def create_event(self, summary, start_time, end_time, description="", attendees=None, location="", calendar_id="primary"):
        new_event = {
            "id": f"evt_{len(self._events) + 1:03d}",
            "summary": summary,
            "description": description,
            "start": start_time,
            "end": end_time,
            "location": location,
            "attendees": [{"email": e, "status": "needsAction"} for e in (attendees or [])],
            "status": "confirmed",
            "html_link": "",
        }
        self._events.append(new_event)
        return {"event": new_event, "status": "created"}

    def update_event(self, event_id, updates, calendar_id="primary"):
        for evt in self._events:
            if evt["id"] == event_id:
                evt.update({k: v for k, v in updates.items() if k in evt})
                return {"event": evt, "status": "updated"}
        return {"error": "Event not found", "code": 404}

    def delete_event(self, event_id, calendar_id="primary"):
        self._events = [e for e in self._events if e["id"] != event_id]
        return {"status": "deleted", "event_id": event_id}

    def find_free_slots(self, time_min, time_max, duration_minutes=30, calendar_ids=None):
        # Return some mock free slots
        return {
            "free_slots": [
                {"start": "2025-03-17T10:00:00Z", "end": "2025-03-17T14:00:00Z"},
                {"start": "2025-03-17T15:00:00Z", "end": "2025-03-17T17:00:00Z"},
                {"start": "2025-03-18T09:00:00Z", "end": "2025-03-18T11:00:00Z"},
            ],
            "count": 3,
        }


async def setup_test_db():
    """Create a fresh in-memory SQLite database for testing."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return session_factory


async def setup_scenario(db: AsyncSession, scenario: EvalScenario) -> int:
    """Set up user with pre-populated memory for a scenario. Returns user_id."""
    user = User(email="test@example.com", name="Test User", timezone="America/New_York")
    db.add(user)
    await db.commit()
    await db.refresh(user)

    mm = MemoryManager(db, user.id)

    for rule in scenario.rules:
        stype, sparams = extract_structured_params(rule["rule_text"])
        await mm.add_rule(
            rule["rule_text"], rule.get("category", "scheduling"),
            structured_type=stype, structured_params=sparams,
        )

    for contact in scenario.contacts:
        await mm.add_contact(
            contact["name"], contact["email"], contact.get("relationship_note", "")
        )

    for key, value in scenario.preferences.items():
        await mm.set_preference(key, value)

    return user.id


async def run_scenario(
    scenario: EvalScenario, use_mock_calendar: bool = True
) -> EvalResult:
    """Run a single evaluation scenario with its own isolated DB."""
    logger.info(f"Running scenario: {scenario.name}")
    start = time.time()

    # Fresh DB per scenario to avoid UNIQUE constraint conflicts
    session_factory = await setup_test_db()
    async with session_factory() as db:
        try:
            user_id = await setup_scenario(db, scenario)

            calendar_client = MockGoogleCalendarClient() if use_mock_calendar else None

            # Handle the edge case scenario where calendar is intentionally not connected
            if scenario.name == "calendar_not_connected":
                calendar_client = None

            agent = CalendarAgent(
                db=db,
                user_id=user_id,
                calendar_client=calendar_client,
            )

            result = await agent.process_message(scenario.user_message)

            # Extract tool calls from traces
            tool_calls = [
                t["action"] for t in agent.tracer.traces
                if t["action"].startswith("tool_call:")
            ]

            duration_ms = int((time.time() - start) * 1000)

            eval_result = score_scenario(
                scenario=scenario,
                response_text=result["response"],
                tool_calls_made=tool_calls,
                traces=agent.tracer.traces,
                had_calendar=calendar_client is not None,
            )
            eval_result.duration_ms = duration_ms

            status = "PASS" if eval_result.passed else "FAIL"
            logger.info(
                f"  [{status}] {scenario.name} — score={eval_result.score:.2f} "
                f"({duration_ms}ms)"
            )
            return eval_result

        except Exception as e:
            logger.error(f"  [ERROR] {scenario.name}: {e}")
            return EvalResult(
                scenario_name=scenario.name,
                passed=False,
                score=0.0,
                error=str(e),
                duration_ms=int((time.time() - start) * 1000),
            )


async def run_all(categories: list[str] | None = None):
    """Run all evaluation scenarios and generate report."""
    scenarios = SCENARIOS
    if categories:
        scenarios = [s for s in scenarios if s.category in categories]

    logger.info(f"Running {len(scenarios)} evaluation scenarios...")
    results = []

    for scenario in scenarios:
        result = await run_scenario(scenario)
        results.append(result)

    # Generate report
    report = generate_report(results)

    # Print summary
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    print("\n" + "=" * 60)
    print(f"  EVALUATION COMPLETE: {passed}/{total} passed ({passed/total*100:.0f}%)")
    print("=" * 60)
    print(report)

    # Save report
    report_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "EVALUATION.md")
    with open(report_path, "w") as f:
        f.write(report)
    logger.info(f"Report saved to {report_path}")

    return results


if __name__ == "__main__":
    categories = sys.argv[1:] if len(sys.argv) > 1 else None
    asyncio.run(run_all(categories))
