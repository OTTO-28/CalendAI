"""Structured logging and agent decision tracing."""

import logging
import json
import time
import datetime
from contextlib import contextmanager
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from src.models import AgentTrace

# Configure structured logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger("calendai")


def _compact(data: dict | None, max_len: int = 200) -> str:
    """Compact JSON representation for log lines."""
    if data is None:
        return ""
    try:
        text = json.dumps(data, default=str, ensure_ascii=False)
        if len(text) > max_len:
            return text[:max_len] + "…"
        return text
    except Exception:
        return str(data)[:max_len]


class AgentTracer:
    """Records agent actions for observability. Each instance tracks one conversation turn."""

    def __init__(self, user_id: int, conversation_id: int | None = None):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.traces: list[dict[str, Any]] = []
        self._current_start: float | None = None

    @contextmanager
    def trace_action(self, action: str, input_data: dict | None = None):
        """Context manager to trace a single agent action with timing."""
        start = time.time()
        result = {"output": None, "error": None}
        try:
            yield result
        except Exception as e:
            result["error"] = str(e)
            logger.error(
                f"TRACE | user={self.user_id} | conv={self.conversation_id} | "
                f"action={action} | ERROR: {e}"
            )
            raise
        finally:
            duration_ms = int((time.time() - start) * 1000)
            trace = {
                "action": action,
                "input_data": input_data,
                "output_data": result.get("output"),
                "error": result.get("error"),
                "duration_ms": duration_ms,
                "timestamp": datetime.datetime.utcnow().isoformat(),
            }
            self.traces.append(trace)
            logger.info(
                f"TRACE | user={self.user_id} | conv={self.conversation_id} | "
                f"action={action} | duration={duration_ms}ms | "
                f"input={_compact(input_data)} | error={result.get('error')}"
            )

    def record(self, action: str, input_data: dict | None = None,
               output_data: dict | None = None, reasoning: str | None = None,
               error: str | None = None, duration_ms: int = 0):
        """Directly record a trace entry with rich logging."""
        trace = {
            "action": action,
            "input_data": input_data,
            "output_data": output_data,
            "reasoning": reasoning,
            "error": error,
            "duration_ms": duration_ms,
            "timestamp": datetime.datetime.utcnow().isoformat(),
        }
        self.traces.append(trace)

        # Build descriptive log line
        parts = [
            f"TRACE | user={self.user_id}",
            f"conv={self.conversation_id}",
            f"action={action}",
        ]

        if duration_ms:
            parts.append(f"duration={duration_ms}ms")

        if reasoning:
            parts.append(f"reasoning={reasoning}")

        if input_data:
            parts.append(f"input={_compact(input_data)}")

        if output_data:
            parts.append(f"output={_compact(output_data)}")

        log_line = " | ".join(parts)

        if error:
            logger.error(f"{log_line} | ERROR: {error}")
        else:
            logger.info(log_line)

        # DEBUG level: full untruncated data
        if input_data:
            logger.debug(f"  FULL_INPUT: {json.dumps(input_data, default=str)}")
        if output_data:
            logger.debug(f"  FULL_OUTPUT: {json.dumps(output_data, default=str)}")

    def record_llm_response(self, round_num: int, stop_reason: str,
                            usage: Any, model: str):
        """Log Claude API response metadata for each round."""
        input_tokens = getattr(usage, "input_tokens", 0)
        output_tokens = getattr(usage, "output_tokens", 0)
        logger.info(
            f"TRACE | user={self.user_id} | conv={self.conversation_id} | "
            f"llm_round={round_num} | model={model} | stop_reason={stop_reason} | "
            f"tokens_in={input_tokens} tokens_out={output_tokens}"
        )

    async def persist(self, db: AsyncSession):
        """Save all traces to the database."""
        for trace in self.traces:
            db_trace = AgentTrace(
                user_id=self.user_id,
                conversation_id=self.conversation_id,
                action=trace["action"],
                input_data=trace.get("input_data"),
                output_data=trace.get("output_data"),
                reasoning=trace.get("reasoning"),
                error=trace.get("error"),
                duration_ms=trace.get("duration_ms", 0),
            )
            db.add(db_trace)
        await db.commit()

    def get_summary(self) -> list[dict]:
        """Return a summary of all actions taken for API response."""
        return [
            {
                "action": t["action"],
                "duration_ms": t.get("duration_ms", 0),
                "error": t.get("error"),
                "reasoning": t.get("reasoning"),
                "input_summary": self._truncate_data(t.get("input_data")),
                "output_summary": self._truncate_data(t.get("output_data")),
            }
            for t in self.traces
        ]

    @staticmethod
    def _truncate_data(data: dict | None, max_len: int = 300) -> str | None:
        """Convert dict to compact JSON string, truncated for display."""
        if data is None:
            return None
        try:
            text = json.dumps(data, default=str)
            if len(text) > max_len:
                return text[:max_len] + "..."
            return text
        except Exception:
            return str(data)[:max_len]
