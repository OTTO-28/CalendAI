"""Google OAuth 2.0 authentication routes."""

import datetime
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import get_settings
from src.database import get_db
from src.models import User
from src.calendar.google_calendar import SCOPES

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

# Store OAuth state temporarily (in production, use Redis or session store)
_oauth_states: dict[str, dict] = {}


def _create_flow() -> Flow:
    settings = get_settings()
    flow = Flow.from_client_config(
        client_config={
            "web": {
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [settings.google_redirect_uri],
            }
        },
        scopes=SCOPES,
    )
    flow.redirect_uri = settings.google_redirect_uri
    return flow


@router.get("/login")
async def login():
    """Initiate Google OAuth flow."""
    flow = _create_flow()
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    _oauth_states[state] = {"created_at": datetime.datetime.utcnow().isoformat()}
    return RedirectResponse(url=authorization_url)


@router.get("/callback")
async def callback(request: Request, db: AsyncSession = Depends(get_db)):
    """Handle Google OAuth callback."""
    code = request.query_params.get("code")
    state = request.query_params.get("state")

    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing code or state parameter")

    if state not in _oauth_states:
        raise HTTPException(status_code=400, detail="Invalid OAuth state")

    del _oauth_states[state]

    flow = _create_flow()
    flow.fetch_token(code=code)
    credentials = flow.credentials

    # Get user info from Google userinfo endpoint
    import httpx
    email = ""
    name = ""

    async with httpx.AsyncClient() as http_client:
        resp = await http_client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {credentials.token}"},
        )
        logger.info(f"Userinfo response: {resp.status_code}")
        if resp.status_code == 200:
            info = resp.json()
            email = info.get("email", "")
            name = info.get("name", "")
        else:
            logger.error(f"Userinfo failed: {resp.status_code} - {resp.text}")
            # Try id_token as fallback
            try:
                from google.oauth2 import id_token
                from google.auth.transport import requests as google_requests
                id_info = id_token.verify_oauth2_token(
                    credentials.id_token,
                    google_requests.Request(),
                    get_settings().google_client_id,
                )
                email = id_info.get("email", "")
                name = id_info.get("name", "")
            except Exception as e:
                logger.error(f"id_token fallback also failed: {e}")
                raise HTTPException(
                    status_code=400,
                    detail=f"Could not fetch user info. Try re-authenticating at /auth/login",
                )

    # Upsert user
    stmt = select(User).where(User.email == email)
    result = await db.execute(stmt)
    user = result.scalars().first()

    if user:
        user.google_access_token = credentials.token
        user.google_refresh_token = credentials.refresh_token or user.google_refresh_token
        user.google_token_expiry = credentials.expiry
        user.name = name or user.name
    else:
        user = User(
            email=email,
            name=name,
            google_access_token=credentials.token,
            google_refresh_token=credentials.refresh_token,
            google_token_expiry=credentials.expiry,
            timezone="Asia/Kolkata",
        )
        db.add(user)

    await db.commit()
    await db.refresh(user)

    logger.info(f"User authenticated: {email} (id={user.id})")

    # Redirect to Streamlit UI after successful auth
    return RedirectResponse(url="http://localhost:8501")


@router.get("/users")
async def list_users(db: AsyncSession = Depends(get_db)):
    """List authenticated users (for UI auto-detection)."""
    stmt = (
        select(User)
        .where(User.google_access_token.isnot(None))
        .order_by(User.created_at.desc())
        .limit(10)
    )
    result = await db.execute(stmt)
    users = result.scalars().all()
    return [
        {
            "user_id": u.id,
            "email": u.email,
            "name": u.name,
            "timezone": u.timezone,
            "has_calendar": bool(u.google_access_token),
        }
        for u in users
    ]


@router.get("/me")
async def get_current_user(user_id: int, db: AsyncSession = Depends(get_db)):
    """Get current user info."""
    stmt = select(User).where(User.id == user_id)
    result = await db.execute(stmt)
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "user_id": user.id,
        "email": user.email,
        "name": user.name,
        "timezone": user.timezone,
        "has_calendar": bool(user.google_access_token),
    }
