"""Tool definitions for the calendar agent. Maps to Anthropic tool-use schema."""

TOOLS = [
    {
        "name": "list_events",
        "description": (
            "List calendar events within a time range. Returns event summaries, times, "
            "attendees, and IDs. Use this to check what's on the user's calendar."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "time_min": {
                    "type": "string",
                    "description": "Start of time range in ISO 8601 format (e.g. '2025-03-15T09:00:00Z'). Defaults to now.",
                },
                "time_max": {
                    "type": "string",
                    "description": "End of time range in ISO 8601 format. Defaults to 7 days from now.",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of events to return. Default 20.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "create_event",
        "description": (
            "Create a new calendar event. Always check user rules before creating — "
            "respect constraints like blocked times, preferred durations, etc."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "Event title/summary.",
                },
                "start_time": {
                    "type": "string",
                    "description": "Event start in ISO 8601 format (e.g. '2025-03-15T14:00:00Z').",
                },
                "end_time": {
                    "type": "string",
                    "description": "Event end in ISO 8601 format.",
                },
                "description": {
                    "type": "string",
                    "description": "Event description/notes.",
                },
                "attendees": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of attendee email addresses.",
                },
                "location": {
                    "type": "string",
                    "description": "Event location.",
                },
            },
            "required": ["summary", "start_time", "end_time"],
        },
    },
    {
        "name": "update_event",
        "description": (
            "Update an existing calendar event. Provide the event ID and only the fields to change."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "event_id": {
                    "type": "string",
                    "description": "The ID of the event to update.",
                },
                "summary": {"type": "string", "description": "New event title."},
                "start_time": {"type": "string", "description": "New start time in ISO 8601."},
                "end_time": {"type": "string", "description": "New end time in ISO 8601."},
                "description": {"type": "string", "description": "New description."},
                "attendees": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Updated attendee email list.",
                },
                "location": {"type": "string", "description": "New location."},
            },
            "required": ["event_id"],
        },
    },
    {
        "name": "delete_event",
        "description": "Delete/cancel a calendar event by its ID.",
        "input_schema": {
            "type": "object",
            "properties": {
                "event_id": {
                    "type": "string",
                    "description": "The ID of the event to delete.",
                },
            },
            "required": ["event_id"],
        },
    },
    {
        "name": "find_free_slots",
        "description": (
            "Find available time slots across calendars. Useful for scheduling meetings "
            "when you need to find a time that works for everyone."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "time_min": {
                    "type": "string",
                    "description": "Start of search range in ISO 8601.",
                },
                "time_max": {
                    "type": "string",
                    "description": "End of search range in ISO 8601.",
                },
                "duration_minutes": {
                    "type": "integer",
                    "description": "Required meeting duration in minutes. Default 30.",
                },
                "attendee_emails": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Email addresses of other attendees to check availability for.",
                },
            },
            "required": ["time_min", "time_max"],
        },
    },
    {
        "name": "lookup_contact",
        "description": (
            "Look up a contact by name to find their email address. Use this when the user "
            "mentions someone by name (e.g. 'Schedule with Alex')."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "The name (or partial name) to search for.",
                },
            },
            "required": ["name"],
        },
    },
    {
        "name": "save_contact",
        "description": "Save a new contact to the user's address book for future reference.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Contact's name."},
                "email": {"type": "string", "description": "Contact's email address."},
                "relationship": {
                    "type": "string",
                    "description": "Relationship note (e.g. 'manager', 'CEO', 'teammate').",
                },
            },
            "required": ["name", "email"],
        },
    },
    {
        "name": "save_rule",
        "description": (
            "Save a scheduling rule/constraint from the user. Examples: "
            "'No meetings before 10 AM', 'Keep Friday afternoons free for deep work'. "
            "These rules will be enforced on ALL future scheduling."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "rule_text": {
                    "type": "string",
                    "description": "The rule in natural language.",
                },
                "category": {
                    "type": "string",
                    "enum": ["scheduling", "availability", "priority"],
                    "description": "Rule category. Default: scheduling.",
                },
            },
            "required": ["rule_text"],
        },
    },
    {
        "name": "save_preference",
        "description": "Save or update a user preference (e.g. default meeting duration, timezone).",
        "input_schema": {
            "type": "object",
            "properties": {
                "key": {
                    "type": "string",
                    "description": "Preference key (e.g. 'default_meeting_duration', 'preferred_meeting_time').",
                },
                "value": {
                    "type": "string",
                    "description": "Preference value.",
                },
            },
            "required": ["key", "value"],
        },
    },
    {
        "name": "check_conflicts",
        "description": (
            "Check if a proposed event time conflicts with user scheduling rules. "
            "Use this BEFORE creating/updating events to validate the time slot. "
            "Returns any rule violations and suggested alternative times."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "start_time": {
                    "type": "string",
                    "description": "Proposed event start in ISO 8601 format.",
                },
                "end_time": {
                    "type": "string",
                    "description": "Proposed event end in ISO 8601 format.",
                },
                "summary": {
                    "type": "string",
                    "description": "Event title (optional, for context).",
                },
            },
            "required": ["start_time", "end_time"],
        },
    },
]
