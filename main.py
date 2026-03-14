"""CalendAI - Intelligent Calendar Agent API."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.database import init_db
from src.api.auth import router as auth_router
from src.api.chat import router as chat_router
from src.api.calendar import router as calendar_router

logger = logging.getLogger("calendai")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database on startup."""
    logger.info("Starting CalendAI...")
    await init_db()
    logger.info("Database initialized.")
    yield
    logger.info("Shutting down CalendAI.")


app = FastAPI(
    title="CalendAI",
    description="Intelligent AI Calendar Agent — manages your time so you don't have to.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(calendar_router)


@app.get("/")
async def root():
    return {
        "name": "CalendAI",
        "version": "1.0.0",
        "description": "Intelligent AI Calendar Agent",
        "docs": "/docs",
    }


@app.get("/health")
async def health():
    return {"status": "healthy"}
