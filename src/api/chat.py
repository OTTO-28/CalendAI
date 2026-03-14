"""Chat endpoint: the main agent interaction API."""

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse

from src.database import get_db, async_session
from src.models import User, Conversation, Message
from src.agent.engine import CalendarAgent
from src.calendar.google_calendar import GoogleCalendarClient

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    user_id: int
    message: str
    conversation_id: int | None = None


class ChatResponse(BaseModel):
    response: str
    conversation_id: int
    traces: list[dict[str, Any]] = []
    tool_rounds: int = 0
    duration_ms: int = 0


async def _setup_agent(request: ChatRequest, db: AsyncSession) -> tuple[CalendarAgent, int, list[dict]]:
    """Common setup for both sync and streaming chat endpoints."""
    # Fetch user
    stmt = select(User).where(User.id == request.user_id)
    result = await db.execute(stmt)
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found. Please authenticate first.")

    # Get or create conversation
    conversation_id = request.conversation_id
    if conversation_id:
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user.id,
        )
        result = await db.execute(stmt)
        conversation = result.scalars().first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        conversation = Conversation(user_id=user.id)
        db.add(conversation)
        await db.commit()
        await db.refresh(conversation)
        conversation_id = conversation.id

    # Save user message
    user_msg = Message(
        conversation_id=conversation_id,
        role="user",
        content=request.message,
    )
    db.add(user_msg)
    await db.commit()

    # Load conversation history
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at)
    )
    result = await db.execute(stmt)
    messages = result.scalars().all()

    history = []
    for msg in messages[:-1]:
        history.append({"role": msg.role, "content": msg.content})

    # Initialize calendar client
    calendar_client = None
    if user.google_access_token:
        calendar_client = GoogleCalendarClient(
            access_token=user.google_access_token,
            refresh_token=user.google_refresh_token,
        )

    agent = CalendarAgent(
        db=db,
        user_id=user.id,
        calendar_client=calendar_client,
        conversation_id=conversation_id,
    )

    return agent, conversation_id, history


@router.post("", response_model=ChatResponse)
async def chat(request: ChatRequest, db: AsyncSession = Depends(get_db)):
    """Send a message to the calendar agent (synchronous)."""
    agent, conversation_id, history = await _setup_agent(request, db)

    agent_result = await agent.process_message(request.message, history)

    # Save assistant response
    assistant_msg = Message(
        conversation_id=conversation_id,
        role="assistant",
        content=agent_result["response"],
    )
    db.add(assistant_msg)
    await db.commit()

    return ChatResponse(
        response=agent_result["response"],
        conversation_id=conversation_id,
        traces=agent_result.get("traces", []),
        tool_rounds=agent_result.get("tool_rounds", 0),
        duration_ms=agent_result.get("duration_ms", 0),
    )


@router.post("/stream")
async def chat_stream(request: ChatRequest):
    """Stream agent response via Server-Sent Events.

    NOTE: We manage the DB session manually inside the generator because
    FastAPI's Depends(get_db) closes the session when the endpoint returns,
    but StreamingResponse runs the generator *after* the endpoint returns.
    """
    async def event_generator():
        async with async_session() as db:
            agent, conversation_id, history = await _setup_agent(request, db)
            full_text = ""

            yield f"event: conversation_id\ndata: {json.dumps({'conversation_id': conversation_id})}\n\n"

            async for event in agent.process_message_stream(request.message, history):
                event_type = event["event"]
                data = event["data"]

                if event_type == "text_delta":
                    full_text += data.get("delta", "")

                yield f"event: {event_type}\ndata: {json.dumps(data)}\n\n"

                if event_type == "done":
                    if full_text.strip():
                        assistant_msg = Message(
                            conversation_id=conversation_id,
                            role="assistant",
                            content=full_text,
                        )
                        db.add(assistant_msg)
                        await db.commit()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations/{user_id}")
async def list_conversations(user_id: int, db: AsyncSession = Depends(get_db)):
    """List all conversations for a user."""
    stmt = (
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.created_at.desc())
    )
    result = await db.execute(stmt)
    conversations = result.scalars().all()
    return [
        {"id": c.id, "created_at": c.created_at.isoformat()}
        for c in conversations
    ]


@router.get("/history/{conversation_id}")
async def get_conversation_history(conversation_id: int, db: AsyncSession = Depends(get_db)):
    """Get full message history for a conversation."""
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at)
    )
    result = await db.execute(stmt)
    messages = result.scalars().all()
    return [
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "created_at": m.created_at.isoformat(),
        }
        for m in messages
    ]
