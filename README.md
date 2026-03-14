# CalendAI — Intelligent Calendar Agent

An AI executive assistant that autonomously manages your calendar. It doesn't just book slots — it understands your life. It knows your scheduling rules, your contacts, and your preferences.

## Features

- **Natural Language Scheduling**: "Schedule a 1:1 with Alex tomorrow at 2pm"
- **Rule Enforcement**: "I never take meetings before 10 AM" → enforced on every future request
- **Contact Resolution**: Say "Alex" and the agent resolves it to the right email
- **Multi-Calendar Availability**: Finds free slots across multiple participants
- **Persistent Memory**: Rules, contacts, and preferences survive across sessions
- **Full Observability**: Every agent decision is traced and auditable

## Tech Stack

| Component | Technology |
|-----------|-----------|
| Backend | FastAPI (Python 3.11) |
| Database | SQLite (async via aiosqlite) |
| AI Engine | Anthropic Claude (tool-use) |
| Calendar | Google Calendar API v3 |
| Auth | Google OAuth 2.0 |

## Quick Start

### 1. Prerequisites

- Python 3.11+
- Google Cloud project with Calendar API enabled
- Anthropic API key

### 2. Setup

```bash
# Clone and install
cd calendai
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Configure
cp .env.example .env
# Edit .env with your API keys
```

### 3. Google OAuth Setup

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a project → Enable Google Calendar API
3. Create OAuth 2.0 credentials (Web application)
4. Add `http://localhost:8000/auth/callback` as authorized redirect URI
5. Copy Client ID and Secret to `.env`

### 4. Run

```bash
uvicorn main:app --reload
```

Visit `http://localhost:8000/docs` for the interactive API docs.

### 5. Authenticate

1. Open `http://localhost:8000/auth/login` in your browser
2. Sign in with Google and grant calendar permissions
3. Note your `user_id` from the response

### 6. Chat with the Agent

```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": 1,
    "message": "What meetings do I have this week?"
  }'
```

## API Endpoints

### Authentication
| Method | Path | Description |
|--------|------|-------------|
| GET | `/auth/login` | Start Google OAuth flow |
| GET | `/auth/callback` | OAuth callback handler |
| GET | `/auth/me?user_id=1` | Get user info |

### Chat (Agent)
| Method | Path | Description |
|--------|------|-------------|
| POST | `/chat` | Send message to agent |
| GET | `/chat/conversations/{user_id}` | List conversations |
| GET | `/chat/history/{conversation_id}` | Get conversation history |

### Calendar & Memory
| Method | Path | Description |
|--------|------|-------------|
| GET | `/calendar/events?user_id=1` | List events |
| POST | `/calendar/events` | Create event |
| DELETE | `/calendar/events/{id}?user_id=1` | Delete event |
| POST | `/calendar/rules` | Add scheduling rule |
| GET | `/calendar/rules?user_id=1` | List rules |
| POST | `/calendar/contacts` | Add contact |
| GET | `/calendar/contacts?user_id=1` | List contacts |
| POST | `/calendar/preferences` | Set preference |
| GET | `/calendar/traces?user_id=1` | View agent traces |

## Agent Capabilities

The agent has access to these tools:

1. **list_events** — View calendar events in a time range
2. **create_event** — Create events with attendees, location, description
3. **update_event** — Modify existing events
4. **delete_event** — Cancel/remove events
5. **find_free_slots** — Find availability across calendars
6. **lookup_contact** — Resolve names to email addresses
7. **save_contact** — Remember new contacts
8. **save_rule** — Store scheduling constraints
9. **save_preference** — Store user preferences

## Example Conversations

**Setting a rule:**
> "I never want meetings before 10 AM"
> → Agent saves rule and confirms it'll be enforced going forward

**Scheduling with a contact:**
> "Schedule a 1:1 with Alex tomorrow at 2pm for 45 minutes"
> → Agent looks up Alex → finds email → creates event with attendee

**Rule enforcement:**
> "Book a standup at 8:30 AM"
> → Agent warns about 10 AM rule → suggests 10 AM instead

## Running Evaluations

```bash
# Run all scenarios
python -m evals.runner

# Run specific category
python -m evals.runner memory
python -m evals.runner basic multi_user
```

Results are saved to `EVALUATION.md`.

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for detailed system design, trade-offs, and diagrams.

## Project Structure

```
calendai/
├── main.py                 # FastAPI entry point
├── src/
│   ├── config.py           # Settings
│   ├── database.py         # SQLite async setup
│   ├── models.py           # ORM models
│   ├── api/
│   │   ├── auth.py         # Google OAuth
│   │   ├── chat.py         # Agent chat endpoint
│   │   └── calendar.py     # Calendar & memory CRUD
│   ├── agent/
│   │   ├── engine.py       # Core agent loop
│   │   └── tools.py        # Tool definitions
│   ├── calendar/
│   │   └── google_calendar.py  # Google Calendar client
│   ├── memory/
│   │   ├── manager.py      # Memory CRUD
│   │   └── retrieval.py    # Context injection
│   └── observability/
│       └── logger.py       # Tracing & logging
├── evals/
│   ├── runner.py           # Eval runner
│   ├── scenarios.py        # Test cases
│   └── scorer.py           # Scoring logic
└── tests/
    └── test_memory.py      # Unit tests
```
