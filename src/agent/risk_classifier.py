"""Confidence-based risk classification for agent tool calls.

Classifies each tool invocation by risk level to determine
whether it can auto-execute or requires user confirmation.
"""

from enum import Enum


class RiskLevel(str, Enum):
    LOW = "low"        # Auto-execute: read-only operations
    MEDIUM = "medium"  # Auto-execute with enhanced logging: memory writes, simple creates
    HIGH = "high"      # Require user confirmation: deletes, events with attendees, time changes


def classify_risk(tool_name: str, tool_input: dict) -> RiskLevel:
    """Classify the risk level of a tool call based on tool name and parameters.

    Risk heuristics:
    - Read-only operations are always LOW
    - Memory writes (rules, contacts, prefs) are MEDIUM
    - Calendar modifications depend on context:
      - Creating events without attendees: MEDIUM
      - Creating events with attendees (sends invites): HIGH
      - Updating event times/attendees: HIGH
      - Deleting events: always HIGH
    """
    # Read-only operations
    if tool_name in ("list_events", "lookup_contact", "find_free_slots", "check_conflicts"):
        return RiskLevel.LOW

    # Memory writes — reversible, user-scoped
    if tool_name in ("save_rule", "save_contact", "save_preference"):
        return RiskLevel.MEDIUM

    # Deletes are always high risk
    if tool_name == "delete_event":
        return RiskLevel.HIGH

    # Create event — risk depends on whether it sends invites
    if tool_name == "create_event":
        attendees = tool_input.get("attendees", [])
        if attendees and len(attendees) > 0:
            return RiskLevel.HIGH  # Sending calendar invites to other people
        return RiskLevel.MEDIUM

    # Update event — risk depends on what's being changed
    if tool_name == "update_event":
        # Changing times or attendees is high risk
        if any(k in tool_input for k in ("start_time", "end_time", "attendees")):
            return RiskLevel.HIGH
        # Changing just title/description/location is medium
        return RiskLevel.MEDIUM

    return RiskLevel.MEDIUM


def describe_risk(tool_name: str, tool_input: dict, risk: RiskLevel) -> str:
    """Generate a human-readable description of why an action is high-risk."""
    if tool_name == "delete_event":
        return "Deleting a calendar event is permanent and cannot be undone"

    if tool_name == "create_event":
        attendees = tool_input.get("attendees", [])
        summary = tool_input.get("summary", "event")
        if attendees:
            return f"Creating '{summary}' will send calendar invites to {len(attendees)} attendee(s)"
        return f"Creating event: '{summary}'"

    if tool_name == "update_event":
        changes = []
        if "start_time" in tool_input or "end_time" in tool_input:
            changes.append("time change")
        if "attendees" in tool_input:
            changes.append("attendee change")
        return f"Updating event with: {', '.join(changes) or 'modifications'}"

    return f"Executing {tool_name}"
