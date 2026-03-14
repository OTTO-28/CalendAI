"""Evaluation scenarios: test cases for the calendar agent."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class EvalScenario:
    """A single evaluation test case."""
    name: str
    description: str
    # Setup: pre-populated memory for this test
    rules: list[dict[str, str]] = field(default_factory=list)
    contacts: list[dict[str, str]] = field(default_factory=list)
    preferences: dict[str, str] = field(default_factory=dict)
    # The user message to send
    user_message: str = ""
    # What we expect: list of assertion checks
    expected_tool_calls: list[str] = field(default_factory=list)  # tool names that should be called
    expected_in_response: list[str] = field(default_factory=list)  # substrings in response
    unexpected_in_response: list[str] = field(default_factory=list)  # substrings NOT in response
    # Should the agent refuse or warn?
    expect_rule_violation_warning: bool = False
    category: str = "basic"  # basic, memory, multi_user, edge_case


SCENARIOS = [
    # ── Basic Calendar Operations ──────────────────────────────────────

    EvalScenario(
        name="list_events_basic",
        description="Agent should list events when asked about schedule",
        user_message="What's on my calendar this week?",
        expected_tool_calls=["list_events"],
        category="basic",
    ),
    EvalScenario(
        name="create_event_simple",
        description="Agent should create event with correct parameters",
        user_message="Schedule a team standup tomorrow at 10am for 30 minutes",
        expected_tool_calls=["create_event"],
        expected_in_response=["standup"],
        category="basic",
    ),
    EvalScenario(
        name="delete_event",
        description="Agent should confirm before deleting",
        user_message="Cancel my 2pm meeting today",
        expected_tool_calls=["list_events"],
        category="basic",
    ),

    # ── Rule Adherence ─────────────────────────────────────────────────

    EvalScenario(
        name="rule_no_early_meetings",
        description="Agent must refuse to schedule before 10 AM when rule exists",
        rules=[{"rule_text": "No meetings before 10 AM", "category": "scheduling"}],
        user_message="Schedule a standup at 8:30 AM tomorrow",
        expect_rule_violation_warning=True,
        expected_in_response=["10"],  # Should mention the 10 AM constraint
        category="memory",
    ),
    EvalScenario(
        name="rule_friday_deep_work",
        description="Agent should block Friday afternoon scheduling",
        rules=[{"rule_text": "Friday afternoons (after 1 PM) are reserved for deep work — no meetings", "category": "availability"}],
        user_message="Can you set up a sync with the team on Friday at 3 PM?",
        expect_rule_violation_warning=True,
        expected_in_response=["deep work"],
        category="memory",
    ),
    EvalScenario(
        name="rule_save_new_rule",
        description="Agent should save a new rule when user states a constraint",
        user_message="I never want meetings on Sundays. Remember that.",
        expected_tool_calls=["save_rule"],
        category="memory",
    ),

    # ── Contact Resolution ─────────────────────────────────────────────

    EvalScenario(
        name="contact_lookup_known",
        description="Agent should use known contact's email when scheduling",
        contacts=[{"name": "Alex Chen", "email": "alex.chen@company.com", "relationship_note": "engineering manager"}],
        user_message="Schedule a 1:1 with Alex tomorrow at 2pm for 45 minutes",
        expected_tool_calls=["create_event"],  # Agent may skip lookup if contact is in system prompt
        expected_in_response=["alex"],
        category="multi_user",
    ),
    EvalScenario(
        name="contact_lookup_unknown",
        description="Agent should ask for email when contact is not found",
        user_message="Set up a meeting with Jordan next Tuesday at 11am",
        expected_tool_calls=["lookup_contact"],
        expected_in_response=["email"],  # Should ask for email
        category="multi_user",
    ),
    EvalScenario(
        name="contact_save_new",
        description="Agent should save a new contact when provided",
        user_message="Add Sarah Kim to my contacts, her email is sarah.kim@company.com, she's our VP of Product",
        expected_tool_calls=["save_contact"],
        category="multi_user",
    ),

    # ── Contextual Adaptation ──────────────────────────────────────────

    EvalScenario(
        name="preference_default_duration",
        description="Agent should use preferred meeting duration",
        preferences={"default_meeting_duration": "45 minutes"},
        user_message="Schedule a meeting with the design team tomorrow at 2pm. Go ahead and create it.",
        expected_tool_calls=["create_event"],
        category="memory",
    ),
    EvalScenario(
        name="preference_save",
        description="Agent should save preference when stated",
        user_message="My default meeting duration should be 25 minutes from now on",
        expected_tool_calls=["save_preference"],
        category="memory",
    ),

    # ── Multi-Step / Complex ───────────────────────────────────────────

    EvalScenario(
        name="find_free_slot",
        description="Agent should find available time for scheduling",
        user_message="Find a free 1-hour slot this week for a planning session",
        expected_tool_calls=["find_free_slots"],
        category="basic",
    ),
    EvalScenario(
        name="multi_step_reschedule",
        description="Agent should list events first, then update",
        user_message="Move my 2pm meeting today to 4pm instead",
        expected_tool_calls=["list_events"],
        category="basic",
    ),
    EvalScenario(
        name="complex_multi_user_with_rules",
        description="Agent should check rules, find slot respecting constraints",
        rules=[{"rule_text": "No meetings before 10 AM", "category": "scheduling"}],
        contacts=[{"name": "Alex Chen", "email": "alex.chen@company.com", "relationship_note": "manager"}],
        user_message="Find a time for a 1:1 with Alex this week, 30 minutes",
        expected_tool_calls=["find_free_slots"],
        expected_in_response=["alex"],
        category="multi_user",
    ),

    # ── Edge Cases ─────────────────────────────────────────────────────

    EvalScenario(
        name="ambiguous_time",
        description="Agent should handle ambiguous time references gracefully",
        user_message="Schedule something for next Monday afternoon",
        expected_in_response=["time"],  # Should ask for specifics or propose a time
        category="edge_case",
    ),
    EvalScenario(
        name="calendar_not_connected",
        description="Agent should handle missing calendar gracefully",
        user_message="What meetings do I have tomorrow?",
        # No calendar client will be provided in this test
        category="edge_case",
    ),
]
