# CalendAI - Intelligent Calendar Agent

## Project Overview
AI Executive Assistant that autonomously manages calendar scheduling via Google Calendar.
Multi-user, stateful agent with persistent memory, OAuth auth, and evaluation pipeline.

## Tech Stack
- **Backend**: FastAPI (Python 3.11)
- **Database**: SQLite via SQLAlchemy (async with aiosqlite)
- **Calendar**: Google Calendar API
- **AI**: Anthropic Claude API (tool-use pattern)
- **Auth**: Google OAuth 2.0

## Project Structure
```
calendai/
├── main.py                     # FastAPI app entry point
├── src/
│   ├── config.py               # Settings via pydantic-settings
│   ├── database.py             # SQLAlchemy async engine + session
│   ├── models.py               # All SQLAlchemy ORM models
│   ├── api/
│   │   ├── auth.py             # Google OAuth routes
│   │   ├── chat.py             # Agent chat endpoint
│   │   └── calendar.py         # Direct calendar CRUD endpoints
│   ├── agent/
│   │   ├── engine.py           # Core agent loop (tool-use)
│   │   └── tools.py            # Tool definitions for the agent
│   ├── calendar/
│   │   └── google_calendar.py  # Google Calendar API client
│   ├── memory/
│   │   ├── manager.py          # Memory CRUD (rules, contacts, preferences)
│   │   └── retrieval.py        # Context builder for agent prompts
│   └── observability/
│       └── logger.py           # Structured logging + decision trace
├── evals/
│   ├── runner.py               # Evaluation runner
│   ├── scenarios.py            # Test scenario definitions
│   └── scorer.py               # Scoring logic
├── tests/
│   └── test_memory.py
├── docs/
│   └── ARCHITECTURE.md
├── EVALUATION.md
└── README.md
```

## Key Commands
- `pip install -r requirements.txt` — install deps
- `uvicorn main:app --reload` — run dev server
- `python -m evals.runner` — run evaluation suite
- `pytest tests/` — run unit tests

## Design Decisions
- Agent uses Claude tool-use loop (not function-calling shim)
- Memory stored in SQLite for simplicity; structured as rules, contacts, preferences
- Each agent turn produces an ObservabilityTrace for auditability
- Eval pipeline uses mock calendar service to test agent reasoning without real API calls
