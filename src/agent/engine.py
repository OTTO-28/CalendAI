"""Core agent engine: orchestrates Claude tool-use loop with calendar and memory."""

import json
import time
import logging
import datetime
from typing import Any, AsyncGenerator
from zoneinfo import ZoneInfo

import anthropic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.agent.tools import TOOLS
from src.agent.rule_engine import RuleEngine, extract_structured_params
from src.agent.risk_classifier import classify_risk, describe_risk, RiskLevel
from src.calendar.google_calendar import GoogleCalendarClient
from src.memory.manager import MemoryManager
from src.memory.retrieval import build_user_context
from src.models import PendingAction
from src.observability.logger import AgentTracer

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are CalendAI, an intelligent AI executive assistant that manages the user's calendar.
You are personal, proactive, and respect the user's time above all else.

## Your Capabilities
- List, create, update, and delete calendar events
- Find free time slots across multiple calendars
- Remember contacts, scheduling rules, and preferences
- Check availability before scheduling
- **Validate proposed times against user rules** using the check_conflicts tool

## Critical Rules
1. **ALWAYS check user rules before any scheduling action.** If a rule says "no meetings before 10 AM", you MUST enforce it — even if the user doesn't mention it. Use check_conflicts to verify.
2. **Resolve names to emails.** When the user says "schedule with Alex", use lookup_contact first. If not found, ask for the email.
3. **High-risk actions require confirmation.** When the system returns a pending_confirmation response, clearly present the action details to the user and ask them to confirm or reject.
4. **Use the user's timezone** for all time references. The user's timezone is shown in User Context. Convert relative times ("tomorrow at 3pm") to absolute ISO 8601 datetimes **in the user's local timezone** (NOT UTC). For example, if user is in Asia/Kolkata and says "3pm", use `T15:00:00+05:30`.
5. **Save rules and preferences automatically.** If the user expresses a constraint or preference, save it using the appropriate tool so it persists.
6. **Be concise.** Don't over-explain. State what you'll do or what you found, then ask if they need anything else.

## Current Date/Time
{current_datetime}

## User Context
{user_context}
"""

MAX_TOOL_ROUNDS = 10  # Safety limit to prevent infinite loops


def _sanitize_attendees(attendees: Any) -> list[str] | None:
    """Ensure attendees is a proper list. Claude sometimes passes a JSON string."""
    if attendees is None:
        return None
    if isinstance(attendees, str):
        try:
            parsed = json.loads(attendees)
            if isinstance(parsed, list):
                return [str(e) for e in parsed]
        except (json.JSONDecodeError, ValueError):
            # Single email as string
            if "@" in attendees:
                return [attendees]
        return None
    if isinstance(attendees, list):
        return [str(e) for e in attendees]
    return None


class CalendarAgent:
    """Stateful agent that processes user messages through Claude's tool-use loop."""

    def __init__(
        self,
        db: AsyncSession,
        user_id: int,
        calendar_client: GoogleCalendarClient | None = None,
        conversation_id: int | None = None,
    ):
        self.db = db
        self.user_id = user_id
        self.calendar_client = calendar_client
        self.conversation_id = conversation_id
        self.memory = MemoryManager(db, user_id)
        self.tracer = AgentTracer(user_id, conversation_id)
        settings = get_settings()
        self.client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        self.model = settings.anthropic_model

    async def process_message(
        self, user_message: str, conversation_history: list[dict] | None = None
    ) -> dict[str, Any]:
        """Process a user message through the agent loop. Returns final response + traces."""
        start_time = time.time()

        # Check for pending action confirmations first
        pending_result = await self._check_pending_confirmations(user_message)
        if pending_result:
            return pending_result

        # Build system prompt with user context
        user_context = await build_user_context(self.db, self.user_id)
        user = await self.memory.get_user()
        tz_name = user.timezone if user else "UTC"
        try:
            tz = ZoneInfo(tz_name)
        except Exception:
            tz = ZoneInfo("UTC")
        now = datetime.datetime.now(tz).strftime(f"%Y-%m-%dT%H:%M:%S ({tz_name})")
        system = SYSTEM_PROMPT.format(current_datetime=now, user_context=user_context)

        # Build messages
        messages = list(conversation_history or [])
        messages.append({"role": "user", "content": user_message})

        self.tracer.record(
            action="agent_start",
            input_data={"user_message": user_message, "history_length": len(messages) - 1},
            reasoning="Starting agent loop",
        )

        # Tool-use loop
        final_text = ""
        tool_round = 0

        while tool_round < MAX_TOOL_ROUNDS:
            tool_round += 1

            try:
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=4096,
                    system=system,
                    tools=TOOLS,
                    messages=messages,
                )
            except anthropic.APIError as e:
                self.tracer.record(
                    action="api_error",
                    error=str(e),
                    reasoning="Anthropic API call failed",
                )
                return {
                    "response": f"I'm having trouble connecting to my reasoning engine. Please try again. (Error: {e})",
                    "traces": self.tracer.get_summary(),
                }

            # Log LLM response metadata
            self.tracer.record_llm_response(
                round_num=tool_round,
                stop_reason=response.stop_reason,
                usage=response.usage,
                model=self.model,
            )

            # Process response content blocks
            assistant_content = response.content
            messages.append({"role": "assistant", "content": assistant_content})

            # Check if we're done (no tool use)
            if response.stop_reason == "end_turn":
                # Extract text from content blocks
                for block in assistant_content:
                    if hasattr(block, "text"):
                        final_text += block.text
                break

            # Process tool calls
            tool_results = []
            for block in assistant_content:
                if block.type == "tool_use":
                    tool_name = block.name
                    tool_input = block.input

                    self.tracer.record(
                        action=f"tool_call:{tool_name}",
                        input_data=tool_input,
                        reasoning=self._describe_tool_call(tool_name, tool_input),
                    )

                    # Risk classification
                    risk = classify_risk(tool_name, tool_input)
                    if risk != RiskLevel.LOW:
                        self.tracer.record(
                            action="risk_check",
                            input_data={"tool": tool_name, "risk": risk.value},
                            reasoning=f"Risk level: {risk.value} for {tool_name}",
                        )

                    result = await self._execute_tool(tool_name, tool_input)

                    self.tracer.record(
                        action=f"tool_result:{tool_name}",
                        output_data=result if isinstance(result, dict) else {"result": str(result)},
                        reasoning=self._describe_tool_result(tool_name, result),
                    )

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result) if isinstance(result, dict) else str(result),
                    })
                elif hasattr(block, "text"):
                    final_text += block.text

            if tool_results:
                messages.append({"role": "user", "content": tool_results})
            else:
                # No tool calls and not end_turn — shouldn't happen, but break to be safe
                break

        duration_ms = int((time.time() - start_time) * 1000)
        self.tracer.record(
            action="agent_complete",
            output_data={"response_length": len(final_text), "tool_rounds": tool_round},
            duration_ms=duration_ms,
            reasoning=f"Completed in {tool_round} round(s), {len(final_text)} chars",
        )

        # Persist traces
        try:
            await self.tracer.persist(self.db)
        except Exception as e:
            logger.error(f"Failed to persist traces: {e}")

        return {
            "response": final_text,
            "traces": self.tracer.get_summary(),
            "tool_rounds": tool_round,
            "duration_ms": duration_ms,
        }

    async def process_message_stream(
        self, user_message: str, conversation_history: list[dict] | None = None
    ) -> AsyncGenerator[dict, None]:
        """Stream agent responses via SSE events. Yields event dicts."""
        start_time = time.time()

        # Check for pending action confirmations
        pending_result = await self._check_pending_confirmations(user_message)
        if pending_result:
            yield {"event": "text_delta", "data": {"delta": pending_result["response"]}}
            yield {"event": "done", "data": {
                "duration_ms": int((time.time() - start_time) * 1000),
                "tool_rounds": 0,
                "traces": pending_result.get("traces", []),
            }}
            return

        user_context = await build_user_context(self.db, self.user_id)
        user = await self.memory.get_user()
        tz_name = user.timezone if user else "UTC"
        try:
            tz = ZoneInfo(tz_name)
        except Exception:
            tz = ZoneInfo("UTC")
        now = datetime.datetime.now(tz).strftime(f"%Y-%m-%dT%H:%M:%S ({tz_name})")
        system = SYSTEM_PROMPT.format(current_datetime=now, user_context=user_context)

        messages = list(conversation_history or [])
        messages.append({"role": "user", "content": user_message})

        self.tracer.record(
            action="agent_start",
            input_data={"user_message": user_message},
            reasoning="Starting streaming agent loop",
        )

        tool_round = 0
        full_text = ""

        while tool_round < MAX_TOOL_ROUNDS:
            tool_round += 1

            yield {"event": "thinking", "data": {"round": tool_round}}

            try:
                # Use streaming API
                with self.client.messages.stream(
                    model=self.model,
                    max_tokens=4096,
                    system=system,
                    tools=TOOLS,
                    messages=messages,
                ) as stream:
                    # Stream text deltas
                    collected_text = ""
                    for text in stream.text_stream:
                        collected_text += text
                        yield {"event": "text_delta", "data": {"delta": text}}

                    # Get the final message to check for tool use
                    response = stream.get_final_message()

            except anthropic.APIError as e:
                self.tracer.record(action="api_error", error=str(e), reasoning="Streaming API failed")
                yield {"event": "error", "data": {"message": str(e)}}
                return

            self.tracer.record_llm_response(
                round_num=tool_round,
                stop_reason=response.stop_reason,
                usage=response.usage,
                model=self.model,
            )

            assistant_content = response.content
            messages.append({"role": "assistant", "content": assistant_content})

            if response.stop_reason == "end_turn":
                full_text += collected_text
                break

            full_text += collected_text

            # Process tool calls
            tool_results = []
            for block in assistant_content:
                if block.type == "tool_use":
                    tool_name = block.name
                    tool_input = block.input

                    self.tracer.record(
                        action=f"tool_call:{tool_name}",
                        input_data=tool_input,
                        reasoning=self._describe_tool_call(tool_name, tool_input),
                    )

                    yield {"event": "tool_call", "data": {
                        "tool": tool_name,
                        "input": tool_input,
                        "description": self._describe_tool_call(tool_name, tool_input),
                    }}

                    result = await self._execute_tool(tool_name, tool_input)

                    self.tracer.record(
                        action=f"tool_result:{tool_name}",
                        output_data=result if isinstance(result, dict) else {"result": str(result)},
                        reasoning=self._describe_tool_result(tool_name, result),
                    )

                    yield {"event": "tool_result", "data": {
                        "tool": tool_name,
                        "result": self._describe_tool_result(tool_name, result),
                    }}

                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result) if isinstance(result, dict) else str(result),
                    })

            if tool_results:
                messages.append({"role": "user", "content": tool_results})
            else:
                break

        duration_ms = int((time.time() - start_time) * 1000)
        self.tracer.record(
            action="agent_complete",
            output_data={"tool_rounds": tool_round},
            duration_ms=duration_ms,
            reasoning=f"Stream completed in {tool_round} round(s)",
        )

        try:
            await self.tracer.persist(self.db)
        except Exception as e:
            logger.error(f"Failed to persist traces: {e}")

        yield {"event": "done", "data": {
            "duration_ms": duration_ms,
            "tool_rounds": tool_round,
            "traces": self.tracer.get_summary(),
        }}

    async def _check_pending_confirmations(self, user_message: str) -> dict | None:
        """Check if the user message is confirming/rejecting a pending action."""
        msg_lower = user_message.lower().strip()
        confirm_phrases = {"yes", "confirm", "go ahead", "do it", "approved", "approve", "ok", "okay", "yep", "sure", "yeah"}
        reject_phrases = {"no", "cancel", "reject", "don't", "stop", "nope", "nevermind", "never mind"}

        is_confirm = any(msg_lower.startswith(p) or msg_lower == p for p in confirm_phrases)
        is_reject = any(msg_lower.startswith(p) or msg_lower == p for p in reject_phrases)

        if not is_confirm and not is_reject:
            return None

        # Check for pending actions
        stmt = (
            select(PendingAction)
            .where(
                PendingAction.user_id == self.user_id,
                PendingAction.status == "pending",
            )
            .order_by(PendingAction.created_at.desc())
            .limit(1)
        )
        result = await self.db.execute(stmt)
        pending = result.scalars().first()

        if not pending:
            return None

        if is_confirm:
            pending.status = "approved"
            await self.db.commit()

            self.tracer.record(
                action="confirmation_approved",
                input_data={"action_id": pending.id, "tool": pending.tool_name},
                reasoning=f"User approved: {pending.description}",
            )

            # Execute the pending action
            exec_result = await self._execute_tool_direct(pending.tool_name, pending.tool_input)

            self.tracer.record(
                action=f"tool_result:{pending.tool_name}",
                output_data=exec_result if isinstance(exec_result, dict) else {"result": str(exec_result)},
                reasoning=self._describe_tool_result(pending.tool_name, exec_result),
            )

            try:
                await self.tracer.persist(self.db)
            except Exception:
                pass

            desc = self._describe_tool_result(pending.tool_name, exec_result)
            if exec_result.get("error"):
                response = f"I tried to execute the action but encountered an error: {exec_result['error']}"
            else:
                response = f"Done! {desc}."

            return {
                "response": response,
                "traces": self.tracer.get_summary(),
                "tool_rounds": 0,
                "duration_ms": 0,
            }

        elif is_reject:
            pending.status = "rejected"
            await self.db.commit()

            self.tracer.record(
                action="confirmation_rejected",
                input_data={"action_id": pending.id, "tool": pending.tool_name},
                reasoning=f"User rejected: {pending.description}",
            )

            try:
                await self.tracer.persist(self.db)
            except Exception:
                pass

            return {
                "response": f"Cancelled. The action \"{pending.description}\" has been discarded.",
                "traces": self.tracer.get_summary(),
                "tool_rounds": 0,
                "duration_ms": 0,
            }

        return None

    async def _execute_tool(self, tool_name: str, tool_input: dict) -> dict[str, Any]:
        """Execute a tool call with rule enforcement and risk gating."""
        try:
            # Sanitize attendees early so risk classifier and rule engine see a proper list
            if "attendees" in tool_input:
                tool_input["attendees"] = _sanitize_attendees(tool_input["attendees"])

            # ── Rule enforcement for calendar writes ──
            if tool_name in ("create_event", "update_event"):
                start = tool_input.get("start_time")
                end = tool_input.get("end_time")
                if start and end:
                    rules = await self.memory.get_rules()
                    engine = RuleEngine(rules)
                    report = engine.check_event(start, end, tool_input.get("summary", ""))

                    if report.has_conflicts:
                        self.tracer.record(
                            action="rule_violation",
                            input_data=report.to_dict(),
                            reasoning=f"Blocked by {len(report.violations)} rule(s)",
                        )
                        return {
                            "blocked": True,
                            "reason": "Event violates user scheduling rules",
                            "violations": [v.to_dict() for v in report.violations],
                            "suggestions": report.suggestions,
                            "message": "This event conflicts with the user's rules. Inform them of the conflict and suggest alternatives.",
                        }

            # ── Risk-based confirmation gate ──
            risk = classify_risk(tool_name, tool_input)
            if risk == RiskLevel.HIGH:
                description = describe_risk(tool_name, tool_input, risk)
                pending = PendingAction(
                    user_id=self.user_id,
                    conversation_id=self.conversation_id,
                    tool_name=tool_name,
                    tool_input=tool_input,
                    description=description,
                    risk_level=risk.value,
                )
                self.db.add(pending)
                await self.db.commit()
                await self.db.refresh(pending)

                self.tracer.record(
                    action="pending_confirmation",
                    input_data={"action_id": pending.id, "tool": tool_name, "risk": risk.value},
                    reasoning=f"High-risk action queued for confirmation: {description}",
                )

                return {
                    "pending_confirmation": True,
                    "action_id": pending.id,
                    "risk_level": risk.value,
                    "description": description,
                    "message": f"⚠️ This action requires user confirmation: {description}. Please ask the user to confirm or cancel.",
                }

            # ── Execute the tool ──
            return await self._execute_tool_direct(tool_name, tool_input)

        except Exception as e:
            logger.error(f"Tool execution error ({tool_name}): {e}")
            return {"error": f"Tool '{tool_name}' failed: {str(e)}"}

    async def _execute_tool_direct(self, tool_name: str, tool_input: dict) -> dict[str, Any]:
        """Execute a tool call directly (no risk/rule checks). Used after confirmation."""
        match tool_name:
            case "list_events":
                return self._require_calendar().list_events(
                    time_min=tool_input.get("time_min"),
                    time_max=tool_input.get("time_max"),
                    max_results=tool_input.get("max_results", 20),
                )

            case "create_event":
                return self._require_calendar().create_event(
                    summary=tool_input["summary"],
                    start_time=tool_input["start_time"],
                    end_time=tool_input["end_time"],
                    description=tool_input.get("description", ""),
                    attendees=_sanitize_attendees(tool_input.get("attendees")),
                    location=tool_input.get("location", ""),
                )

            case "update_event":
                event_id = tool_input.pop("event_id")
                return self._require_calendar().update_event(
                    event_id=event_id, updates=tool_input
                )

            case "delete_event":
                return self._require_calendar().delete_event(
                    event_id=tool_input["event_id"]
                )

            case "find_free_slots":
                calendar_ids = ["primary"]
                attendee_emails = tool_input.get("attendee_emails", [])
                if attendee_emails:
                    calendar_ids.extend(attendee_emails)
                return self._require_calendar().find_free_slots(
                    time_min=tool_input["time_min"],
                    time_max=tool_input["time_max"],
                    duration_minutes=tool_input.get("duration_minutes", 30),
                    calendar_ids=calendar_ids,
                )

            case "lookup_contact":
                contact = await self.memory.find_contact_by_name(tool_input["name"])
                if contact:
                    return {
                        "found": True,
                        "name": contact.name,
                        "email": contact.email,
                        "relationship": contact.relationship_note,
                    }
                return {"found": False, "message": f"No contact found matching '{tool_input['name']}'."}

            case "save_contact":
                contact = await self.memory.add_contact(
                    name=tool_input["name"],
                    email=tool_input["email"],
                    relationship_note=tool_input.get("relationship", ""),
                )
                return {"saved": True, "name": contact.name, "email": contact.email}

            case "save_rule":
                # Extract structured params for programmatic enforcement
                stype, sparams = extract_structured_params(tool_input["rule_text"])
                rule = await self.memory.add_rule(
                    rule_text=tool_input["rule_text"],
                    category=tool_input.get("category", "scheduling"),
                    structured_type=stype,
                    structured_params=sparams,
                )
                result = {"saved": True, "rule": rule.rule_text, "category": rule.category}
                if stype:
                    result["structured"] = True
                    result["enforcement"] = f"Will be programmatically enforced as '{stype}'"
                else:
                    result["structured"] = False
                    result["enforcement"] = "Will be enforced via prompt context (no structured pattern matched)"
                return result

            case "save_preference":
                pref = await self.memory.set_preference(
                    key=tool_input["key"], value=tool_input["value"]
                )
                return {"saved": True, "key": pref.key, "value": pref.value}

            case "check_conflicts":
                rules = await self.memory.get_rules()
                engine = RuleEngine(rules)
                report = engine.check_event(
                    tool_input["start_time"],
                    tool_input["end_time"],
                    tool_input.get("summary", ""),
                )
                if report.has_conflicts:
                    return {
                        "conflicts_found": True,
                        "violations": [v.to_dict() for v in report.violations],
                        "suggestions": report.suggestions,
                    }
                return {"conflicts_found": False, "message": "No rule conflicts. Time slot is clear."}

            case _:
                return {"error": f"Unknown tool: {tool_name}"}

    @staticmethod
    def _describe_tool_call(tool_name: str, tool_input: dict) -> str:
        """Generate a human-readable description of a tool call."""
        match tool_name:
            case "list_events":
                time_min = tool_input.get("time_min", "now")
                time_max = tool_input.get("time_max", "")
                return f"Checking calendar events ({time_min} to {time_max})"
            case "create_event":
                summary = tool_input.get("summary", "event")
                start = tool_input.get("start_time", "")
                attendees = tool_input.get("attendees", [])
                parts = [f"Creating '{summary}' at {start}"]
                if attendees:
                    parts.append(f"with {len(attendees)} attendee(s)")
                return " ".join(parts)
            case "update_event":
                changes = [k for k in tool_input if k != "event_id"]
                return f"Updating event {tool_input.get('event_id', '')}: changing {', '.join(changes)}"
            case "delete_event":
                return f"Deleting event {tool_input.get('event_id', '')}"
            case "find_free_slots":
                dur = tool_input.get("duration_minutes", 30)
                attendees = tool_input.get("attendee_emails", [])
                if attendees:
                    return f"Finding {dur}-min slots for {len(attendees) + 1} people"
                return f"Finding available {dur}-minute time slots"
            case "lookup_contact":
                return f"Looking up contact '{tool_input.get('name', '')}'"
            case "save_contact":
                return f"Saving contact: {tool_input.get('name', '')} ({tool_input.get('email', '')})"
            case "save_rule":
                return f"Saving scheduling rule: '{tool_input.get('rule_text', '')}'"
            case "save_preference":
                return f"Saving preference: {tool_input.get('key', '')} = {tool_input.get('value', '')}"
            case "check_conflicts":
                return f"Checking rules for conflicts at {tool_input.get('start_time', '')}"
            case _:
                return f"Calling {tool_name}"

    @staticmethod
    def _describe_tool_result(tool_name: str, result: dict) -> str:
        """Generate a human-readable description of a tool result."""
        if result.get("error"):
            return f"Error: {result['error']}"
        if result.get("blocked"):
            violations = result.get("violations", [])
            return f"BLOCKED: {len(violations)} rule violation(s) — {violations[0]['reason'] if violations else 'unknown'}"
        if result.get("pending_confirmation"):
            return f"Awaiting confirmation: {result.get('description', '')}"
        match tool_name:
            case "list_events":
                count = result.get("count", 0)
                events = result.get("events", [])
                summaries = [e.get("summary", "?") for e in events[:3]]
                return f"Found {count} event(s): {', '.join(summaries)}" if summaries else f"Found {count} event(s)"
            case "create_event":
                evt = result.get("event", {})
                start = evt.get("start", "")
                start_str = start.get("dateTime", "") if isinstance(start, dict) else str(start)
                return f"Created: {evt.get('summary', 'event')} at {start_str}"
            case "update_event":
                return "Event updated successfully"
            case "delete_event":
                return "Event deleted"
            case "find_free_slots":
                count = result.get("count", 0)
                return f"Found {count} available slot(s)"
            case "lookup_contact":
                if result.get("found"):
                    return f"Found: {result.get('name', '')} ({result.get('email', '')})"
                return "Contact not found"
            case "save_contact":
                return f"Saved contact: {result.get('name', '')}"
            case "save_rule":
                enforcement = result.get("enforcement", "")
                return f"Rule saved. {enforcement}"
            case "save_preference":
                return f"Preference saved: {result.get('key', '')} = {result.get('value', '')}"
            case "check_conflicts":
                if result.get("conflicts_found"):
                    violations = result.get("violations", [])
                    return f"CONFLICTS: {len(violations)} rule violation(s)"
                return "No conflicts — time slot is clear"
            case _:
                return f"Completed {tool_name}"

    def _require_calendar(self) -> GoogleCalendarClient:
        """Ensure calendar client is available."""
        if not self.calendar_client:
            raise ValueError(
                "Calendar not connected. Please authenticate with Google Calendar first "
                "by visiting /auth/login."
            )
        return self.calendar_client
