"""Programmatic rule engine for hard conflict detection.

This is the critical layer between the LLM and the calendar API.
Rules are enforced programmatically — not via prompt-and-pray.
"""

import re
import logging
from dataclasses import dataclass, field
from datetime import datetime, time as dt_time
from typing import Any

logger = logging.getLogger(__name__)

# Day name mappings
DAY_MAP = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}


@dataclass
class RuleViolation:
    """A single rule violation with context."""
    rule_id: int
    rule_text: str
    reason: str
    severity: str = "hard"  # hard = must block, soft = warn

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "rule_text": self.rule_text,
            "reason": self.reason,
            "severity": self.severity,
        }


@dataclass
class ConflictReport:
    """Result of checking an event against all user rules."""
    violations: list[RuleViolation] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)

    @property
    def has_conflicts(self) -> bool:
        return any(v.severity == "hard" for v in self.violations)

    def to_dict(self) -> dict:
        return {
            "has_conflicts": self.has_conflicts,
            "violations": [v.to_dict() for v in self.violations],
            "suggestions": self.suggestions,
        }


def parse_time_string(s: str) -> dt_time | None:
    """Parse common time formats: '10 AM', '10:00', '2:30 PM', '14:00', '9am'."""
    s = s.strip().lower().replace(".", "")

    # "10am", "2pm", "10 am", "2 pm"
    m = re.match(r"(\d{1,2})\s*(am|pm)", s)
    if m:
        hour = int(m.group(1))
        if m.group(2) == "pm" and hour != 12:
            hour += 12
        elif m.group(2) == "am" and hour == 12:
            hour = 0
        return dt_time(hour, 0)

    # "10:30am", "2:30 pm", "10:30 AM"
    m = re.match(r"(\d{1,2}):(\d{2})\s*(am|pm)", s)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
        if m.group(3) == "pm" and hour != 12:
            hour += 12
        elif m.group(3) == "am" and hour == 12:
            hour = 0
        return dt_time(hour, minute)

    # "14:00", "9:30" (24h)
    m = re.match(r"(\d{1,2}):(\d{2})$", s)
    if m:
        return dt_time(int(m.group(1)), int(m.group(2)))

    # Just a number: "10", "14"
    m = re.match(r"(\d{1,2})$", s)
    if m:
        hour = int(m.group(1))
        if 0 <= hour <= 23:
            return dt_time(hour, 0)

    return None


def extract_structured_params(rule_text: str) -> tuple[str | None, dict[str, Any] | None]:
    """Extract structured rule type and params from natural language rule text.

    Returns (structured_type, structured_params) or (None, None) if no pattern matches.
    """
    text = rule_text.lower().strip()

    # Combined patterns FIRST (before individual ones can match)

    # Pattern: "no meetings before X and after Y"
    m = re.search(r"(?:no|don.?t|never)\s+(?:schedule|book|meetings?|calls?)\s+(?:before|earlier than)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s+(?:and|or)\s+(?:after|later than|past)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)", text)
    if m:
        t1 = parse_time_string(m.group(1))
        t2 = parse_time_string(m.group(2))
        if t1 and t2:
            return "time_block", {"blocked_before": t1.strftime("%H:%M"), "blocked_after": t2.strftime("%H:%M")}

    # Pattern: "no meetings after X and before Y" (reversed order)
    m = re.search(r"(?:no|don.?t|never)\s+(?:schedule|book|meetings?|calls?)\s+(?:after|later than|past)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s+(?:and|or)\s+(?:before|earlier than)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)", text)
    if m:
        t1 = parse_time_string(m.group(1))
        t2 = parse_time_string(m.group(2))
        if t1 and t2:
            return "time_block", {"blocked_after": t1.strftime("%H:%M"), "blocked_before": t2.strftime("%H:%M")}

    # Individual patterns

    # Pattern: "no meetings before X" / "don't schedule before X"
    m = re.search(r"(?:no|don.?t|never|avoid)\s+(?:schedule|book|meetings?|calls?)\s+(?:before|earlier than)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)", text)
    if m:
        t = parse_time_string(m.group(1))
        if t:
            return "time_block", {"blocked_before": t.strftime("%H:%M")}

    # Pattern: "no meetings after X" / "don't schedule after X"
    m = re.search(r"(?:no|don.?t|never|avoid)\s+(?:schedule|book|meetings?|calls?)\s+(?:after|later than|past)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)", text)
    if m:
        t = parse_time_string(m.group(1))
        if t:
            return "time_block", {"blocked_after": t.strftime("%H:%M")}

    # Pattern: "keep DAY free" / "no meetings on DAY" / "block DAY"
    m = re.search(r"(?:keep|no|block|don.?t|never|avoid)\s+(?:meetings?\s+(?:on\s+)?)?(?:on\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)s?\b", text)
    if m:
        day = m.group(1).lower()
        day_num = DAY_MAP.get(day)
        if day_num is not None:
            # Check for "after X" modifier
            after_match = re.search(r"(?:after|from|past)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)", text)
            params: dict[str, Any] = {"blocked_days": [day_num]}
            if after_match:
                t = parse_time_string(after_match.group(1))
                if t:
                    params["blocked_after"] = t.strftime("%H:%M")
            return "day_block", params

    # Pattern: "no meetings on weekends"
    if re.search(r"(?:no|don.?t|never|avoid)\s+(?:schedule|book|meetings?|calls?)\s+(?:on\s+)?weekends?", text):
        return "day_block", {"blocked_days": [5, 6]}

    # Pattern: "max X minutes" / "meetings should be no longer than X"
    m = re.search(r"(?:max|maximum|no longer than|at most|limit.*to)\s+(\d+)\s*(?:min|minutes?|mins?)", text)
    if m:
        return "duration_limit", {"max_duration_minutes": int(m.group(1))}

    # Pattern: "X minute max" / "X min maximum"
    m = re.search(r"(\d+)\s*(?:min|minute|mins?)\s+(?:max|maximum|limit)", text)
    if m:
        return "duration_limit", {"max_duration_minutes": int(m.group(1))}

    return None, None


class RuleEngine:
    """Programmatic rule enforcement — the guardrail between LLM and calendar API."""

    def __init__(self, rules: list[Any]):
        """Initialize with a list of UserRule objects (or dicts with same structure)."""
        self.rules = rules

    def check_event(self, start_time: str, end_time: str, summary: str = "") -> ConflictReport:
        """Check a proposed event against all rules. Returns conflict report."""
        report = ConflictReport()

        try:
            start_dt = self._parse_iso(start_time)
            end_dt = self._parse_iso(end_time)
        except (ValueError, TypeError) as e:
            logger.warning(f"Rule engine: could not parse times: {e}")
            return report

        for rule in self.rules:
            stype = getattr(rule, "structured_type", None) or (rule.get("structured_type") if isinstance(rule, dict) else None)
            sparams = getattr(rule, "structured_params", None) or (rule.get("structured_params") if isinstance(rule, dict) else None)
            rule_text = getattr(rule, "rule_text", "") or (rule.get("rule_text", "") if isinstance(rule, dict) else "")
            rule_id = getattr(rule, "id", 0) or (rule.get("id", 0) if isinstance(rule, dict) else 0)

            if not stype or not sparams:
                continue

            violation = self._evaluate_rule(
                rule_id=rule_id,
                rule_text=rule_text,
                structured_type=stype,
                params=sparams,
                start_dt=start_dt,
                end_dt=end_dt,
            )
            if violation:
                report.violations.append(violation)

        # Generate suggestions if there are violations
        if report.has_conflicts:
            report.suggestions = self._suggest_alternatives(start_dt, end_dt)

        return report

    def _evaluate_rule(self, rule_id: int, rule_text: str, structured_type: str,
                       params: dict, start_dt: datetime, end_dt: datetime) -> RuleViolation | None:
        """Evaluate a single rule against an event."""

        if structured_type == "time_block":
            blocked_before = params.get("blocked_before")
            blocked_after = params.get("blocked_after")

            if blocked_before:
                limit = self._parse_hm(blocked_before)
                event_start = start_dt.time()
                if event_start < limit:
                    return RuleViolation(
                        rule_id=rule_id,
                        rule_text=rule_text,
                        reason=f"Event starts at {event_start.strftime('%I:%M %p')} which is before {limit.strftime('%I:%M %p')}",
                    )

            if blocked_after:
                limit = self._parse_hm(blocked_after)
                event_start = start_dt.time()
                if event_start >= limit:
                    return RuleViolation(
                        rule_id=rule_id,
                        rule_text=rule_text,
                        reason=f"Event starts at {event_start.strftime('%I:%M %p')} which is at or after {limit.strftime('%I:%M %p')}",
                    )

        elif structured_type == "day_block":
            blocked_days = params.get("blocked_days", [])
            blocked_after = params.get("blocked_after")
            event_day = start_dt.weekday()

            if event_day in blocked_days:
                day_name = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][event_day]
                if blocked_after:
                    limit = self._parse_hm(blocked_after)
                    if start_dt.time() >= limit:
                        return RuleViolation(
                            rule_id=rule_id,
                            rule_text=rule_text,
                            reason=f"Event is on {day_name} after {limit.strftime('%I:%M %p')} which is blocked",
                        )
                else:
                    return RuleViolation(
                        rule_id=rule_id,
                        rule_text=rule_text,
                        reason=f"Event is on {day_name} which is a blocked day",
                    )

        elif structured_type == "duration_limit":
            max_minutes = params.get("max_duration_minutes")
            if max_minutes:
                duration = (end_dt - start_dt).total_seconds() / 60
                if duration > max_minutes:
                    return RuleViolation(
                        rule_id=rule_id,
                        rule_text=rule_text,
                        reason=f"Event duration ({int(duration)} min) exceeds maximum ({max_minutes} min)",
                    )

        return None

    def _suggest_alternatives(self, start_dt: datetime, end_dt: datetime) -> list[str]:
        """Generate alternative time suggestions based on violated rules."""
        duration = end_dt - start_dt
        suggestions = []

        for rule in self.rules:
            stype = getattr(rule, "structured_type", None) or (rule.get("structured_type") if isinstance(rule, dict) else None)
            sparams = getattr(rule, "structured_params", None) or (rule.get("structured_params") if isinstance(rule, dict) else None)
            if not stype or not sparams:
                continue

            if stype == "time_block":
                blocked_before = sparams.get("blocked_before")
                if blocked_before:
                    limit = self._parse_hm(blocked_before)
                    if start_dt.time() < limit:
                        alt_start = start_dt.replace(hour=limit.hour, minute=limit.minute)
                        alt_end = alt_start + duration
                        suggestions.append(
                            f"Try {alt_start.strftime('%I:%M %p')} - {alt_end.strftime('%I:%M %p')} instead"
                        )

        if not suggestions:
            suggestions.append("Ask the user for an alternative time that respects their rules")

        return suggestions

    @staticmethod
    def _parse_iso(s: str) -> datetime:
        """Parse ISO 8601 datetime string."""
        # Handle Z suffix
        s = s.replace("Z", "+00:00")
        # Try multiple formats
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S.%f"):
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
        # Fallback: fromisoformat
        return datetime.fromisoformat(s)

    @staticmethod
    def _parse_hm(s: str) -> dt_time:
        """Parse HH:MM string to time object."""
        parts = s.split(":")
        return dt_time(int(parts[0]), int(parts[1]))
