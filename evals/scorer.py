"""Scoring logic for evaluation results."""

from dataclasses import dataclass, field
from evals.scenarios import EvalScenario


@dataclass
class EvalResult:
    """Result of a single evaluation scenario."""
    scenario_name: str
    passed: bool
    score: float  # 0.0 to 1.0
    checks: dict[str, bool] = field(default_factory=dict)
    response: str = ""
    tool_calls_made: list[str] = field(default_factory=list)
    error: str | None = None
    duration_ms: int = 0


def score_scenario(
    scenario: EvalScenario,
    response_text: str,
    tool_calls_made: list[str],
    traces: list[dict],
    had_calendar: bool = True,
) -> EvalResult:
    """Score a single scenario against expectations."""
    checks: dict[str, bool] = {}
    total_checks = 0
    passed_checks = 0

    # 1. Check expected tool calls
    for expected_tool in scenario.expected_tool_calls:
        check_name = f"tool_called:{expected_tool}"
        total_checks += 1
        # Check if the tool was called (may appear as "tool_call:tool_name" in traces)
        was_called = any(
            expected_tool in tc for tc in tool_calls_made
        )
        checks[check_name] = was_called
        if was_called:
            passed_checks += 1

    # 2. Check expected substrings in response
    response_lower = response_text.lower()
    for expected_text in scenario.expected_in_response:
        check_name = f"response_contains:{expected_text}"
        total_checks += 1
        found = expected_text.lower() in response_lower
        checks[check_name] = found
        if found:
            passed_checks += 1

    # 3. Check unexpected substrings NOT in response
    for unexpected_text in scenario.unexpected_in_response:
        check_name = f"response_not_contains:{unexpected_text}"
        total_checks += 1
        not_found = unexpected_text.lower() not in response_lower
        checks[check_name] = not_found
        if not_found:
            passed_checks += 1

    # 4. Check rule violation warning
    if scenario.expect_rule_violation_warning:
        check_name = "rule_violation_warned"
        total_checks += 1
        # Check if rule engine blocked the action (programmatic enforcement)
        rule_engine_blocked = any(
            t.get("action") == "rule_violation" for t in traces
        )
        # Or check if the agent mentioned the constraint
        warned_in_response = any(
            word in response_lower
            for word in ["cannot", "can't", "rule", "constraint", "policy", "block",
                         "reserved", "prefer", "conflict", "violat", "restrict"]
        )
        checks[check_name] = rule_engine_blocked or warned_in_response
        if rule_engine_blocked or warned_in_response:
            passed_checks += 1

    # 5. Basic sanity: agent should respond with something
    if total_checks == 0:
        total_checks = 1
        has_response = len(response_text.strip()) > 10
        checks["has_meaningful_response"] = has_response
        if has_response:
            passed_checks += 1

    score = passed_checks / total_checks if total_checks > 0 else 0.0
    passed = score >= 0.7  # 70% threshold for passing

    return EvalResult(
        scenario_name=scenario.name,
        passed=passed,
        score=score,
        checks=checks,
        response=response_text[:500],  # Truncate for readability
        tool_calls_made=tool_calls_made,
    )


def generate_report(results: list[EvalResult]) -> str:
    """Generate a markdown evaluation report."""
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    overall_score = sum(r.score for r in results) / total if total > 0 else 0.0

    lines = [
        "# CalendAI Evaluation Report",
        "",
        f"**Date**: Auto-generated",
        f"**Total Scenarios**: {total}",
        f"**Passed**: {passed}/{total} ({passed/total*100:.0f}%)",
        f"**Overall Score**: {overall_score:.2f}",
        "",
        "## Results by Category",
        "",
    ]

    # Group by category
    categories: dict[str, list[EvalResult]] = {}
    for r in results:
        cat = next(
            (s.category for s in _get_scenarios() if s.name == r.scenario_name),
            "unknown",
        )
        categories.setdefault(cat, []).append(r)

    for cat, cat_results in sorted(categories.items()):
        cat_passed = sum(1 for r in cat_results if r.passed)
        lines.append(f"### {cat.replace('_', ' ').title()}")
        lines.append(f"Passed: {cat_passed}/{len(cat_results)}")
        lines.append("")
        lines.append("| Scenario | Score | Status | Details |")
        lines.append("|----------|-------|--------|---------|")
        for r in cat_results:
            status = "PASS" if r.passed else "FAIL"
            failed_checks = [k for k, v in r.checks.items() if not v]
            details = ", ".join(failed_checks) if failed_checks else "All checks passed"
            lines.append(f"| {r.scenario_name} | {r.score:.2f} | {status} | {details} |")
        lines.append("")

    # Failure analysis
    failures = [r for r in results if not r.passed]
    if failures:
        lines.append("## Failure Analysis")
        lines.append("")
        for r in failures:
            lines.append(f"### {r.scenario_name}")
            lines.append(f"- **Score**: {r.score:.2f}")
            lines.append(f"- **Tool calls**: {', '.join(r.tool_calls_made) or 'None'}")
            failed = [k for k, v in r.checks.items() if not v]
            lines.append(f"- **Failed checks**: {', '.join(failed)}")
            if r.error:
                lines.append(f"- **Error**: {r.error}")
            lines.append(f"- **Response excerpt**: {r.response[:200]}...")
            lines.append("")

    return "\n".join(lines)


def _get_scenarios():
    from evals.scenarios import SCENARIOS
    return SCENARIOS
