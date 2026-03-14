# CalendAI Architecture

## Overview

CalendAI is a stateful, multi-user AI agent that manages calendars via natural language. It integrates with Google Calendar through OAuth 2.0 and uses Anthropic Claude's tool-use capability for intelligent reasoning.

```
┌─────────────────────────────────────────────────────────────┐
│                      FastAPI Server                         │
│  ┌──────────┐  ┌──────────┐  ┌────────────────────────┐    │
│  │ Auth API │  │ Chat API │  │ Calendar/Memory API    │    │
│  └────┬─────┘  └────┬─────┘  └───────────┬────────────┘    │
│       │              │                    │                  │
│       │         ┌────▼─────────────┐      │                  │
│       │         │  Agent Engine    │      │                  │
│       │         │  (Claude Tool    │      │                  │
│       │         │   Use Loop)      │      │                  │
│       │         └──┬────┬────┬────┘      │                  │
│       │            │    │    │            │                  │
│  ┌────▼────┐ ┌─────▼┐ ┌▼────▼──┐ ┌──────▼──────┐          │
│  │ Google  │ │Memory│ │Calendar│ │Observability│          │
│  │ OAuth   │ │Module│ │ Client │ │   Tracer    │          │
│  └────┬────┘ └──┬───┘ └──┬─────┘ └──────┬──────┘          │
│       │         │        │              │                  │
│       │    ┌────▼────────▼──────────────▼───┐              │
│       │    │         SQLite Database         │              │
│       │    │  Users│Rules│Contacts│Prefs│    │              │
│       │    │  Conversations│Messages│Traces  │              │
│       │    └─────────────────────────────────┘              │
│       │                                                     │
└───────┼─────────────────────────────────────────────────────┘
        │
   ┌────▼──────────────┐
   │  Google Calendar   │
   │  API (v3)          │
   └────────────────────┘
```

## Core Components

### 1. Agent Engine (`src/agent/engine.py`)

The heart of CalendAI. Implements a **Claude tool-use loop**:

1. Receives user message
2. Builds system prompt with **injected user context** (rules, contacts, preferences)
3. Sends to Claude with tool definitions
4. If Claude returns tool calls → executes them → feeds results back
5. Repeats until Claude returns a final text response (max 10 rounds)

**Why tool-use over function-calling shims?** Claude's native tool-use provides structured input/output with built-in validation. The agent decides *which* tools to call and in *what order* based on the full context — no rigid orchestration needed.

### 2. Memory Module (`src/memory/`)

Persistent user memory stored in SQLite with three types:

| Type | Purpose | Example |
|------|---------|---------|
| **Rules** | Hard constraints the agent must always enforce | "No meetings before 10 AM" |
| **Contacts** | Name→email resolution for natural references | "Alex" → alex.chen@company.com |
| **Preferences** | Soft defaults for reducing friction | Default meeting duration: 30 min |

**Context Injection**: Before each agent turn, `retrieval.py` builds a natural-language context block from all stored memory and injects it into the system prompt. This means every scheduling decision is made with full awareness of the user's constraints.

**Why not vector search / RAG?** For a calendar agent, the memory corpus is small (typically <100 items per user) and structured. Direct SQL queries are faster, more predictable, and easier to debug than embedding-based retrieval. Rules and contacts are always loaded in full — there's no recall problem to solve.

### 3. Google Calendar Client (`src/calendar/google_calendar.py`)

Thin wrapper over the Google Calendar v3 API with:

- **Credential management**: Auto-refresh via Google's OAuth library
- **Error classification**: Maps HTTP errors to actionable messages (401 → re-auth, 429 → rate limit)
- **FreeBusy API**: Used for multi-calendar availability checks
- **Format normalization**: All events returned in a consistent dict structure

### 4. Observability (`src/observability/logger.py`)

Every agent turn produces an **audit trail**:

- Each tool call is logged with input, output, duration, and any errors
- Reasoning steps are captured for debugging
- All traces are persisted to `agent_traces` table
- Traces are returned in the API response for transparency

This makes it possible to answer: *"Why did the agent schedule this meeting at 3 PM?"* — you can trace back through the tool calls and see it checked rules, looked up a contact, found free slots, and selected the best option.

### 5. Authentication (`src/api/auth.py`)

Standard Google OAuth 2.0 flow:

1. `GET /auth/login` → redirects to Google consent screen
2. Google redirects back to `/auth/callback` with authorization code
3. Server exchanges code for access + refresh tokens
4. Tokens stored in `users` table, associated with the user's email

## Database Schema

```sql
users           -- Core user record + Google tokens
user_rules      -- Scheduling constraints (FK → users)
user_contacts   -- Known people name/email (FK → users)
user_preferences -- Key/value preferences (FK → users)
conversations   -- Chat sessions (FK → users)
messages        -- Individual messages (FK → conversations)
agent_traces    -- Observability logs (FK → users)
```

All tables use SQLAlchemy ORM with async SQLite (aiosqlite). Migrations are handled via `create_all` on startup — sufficient for an MVP, would use Alembic in production.

## Design Trade-offs

### Model Choice: Claude Sonnet vs Opus
We default to **Claude Sonnet** for the agent reasoning. Sonnet provides the best balance of intelligence and latency for tool-use workflows. Opus would give marginally better reasoning on edge cases but at 3-5x the latency per turn — unacceptable for a real-time assistant. The tool-use pattern compensates: even if the model makes a suboptimal first decision, the multi-turn loop allows self-correction.

### SQLite vs PostgreSQL
SQLite is chosen for simplicity — zero config, file-based, works everywhere. For a multi-user production deployment, we'd migrate to PostgreSQL (the async SQLAlchemy layer makes this a config change, not a code change).

### Full Context Injection vs Selective Retrieval
We inject ALL user rules, contacts, and preferences into every system prompt. This guarantees the agent never "forgets" a constraint. The trade-off is token usage — but for typical users with <50 memory items, this is ~500 tokens, well within budget.

### Confirmation Before Actions
The agent is instructed to confirm before creating/modifying/deleting events. This adds a conversational turn but prevents costly mistakes. For power users, this could be made configurable via a preference.

## Evaluation Strategy

See `EVALUATION.md` for detailed results. The evaluation pipeline:

1. **Scenarios** (`evals/scenarios.py`): 16 test cases across 4 categories (basic, memory, multi-user, edge cases)
2. **Mock Calendar**: Tests use `MockGoogleCalendarClient` — deterministic responses without hitting Google's API
3. **Scoring** (`evals/scorer.py`): Each scenario has expected tool calls, response substrings, and rule-violation checks
4. **Runner** (`evals/runner.py`): Fresh in-memory SQLite per scenario, isolated execution

Run with: `python -m evals.runner`
