"""Google Calendar API client with error handling and token refresh."""

import datetime
import logging
from typing import Any

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from src.config import get_settings

logger = logging.getLogger(__name__)

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/calendar.events",
]


class GoogleCalendarClient:
    """Wraps Google Calendar API with retry and error handling."""

    def __init__(self, access_token: str, refresh_token: str | None = None):
        settings = get_settings()
        self.credentials = Credentials(
            token=access_token,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            scopes=SCOPES,
        )
        self.service = build("calendar", "v3", credentials=self.credentials)

    def _handle_error(self, e: HttpError, operation: str) -> dict:
        """Standardized error handling for calendar API calls."""
        status = e.resp.status if e.resp else 0
        logger.error(f"Calendar API error during {operation}: {status} - {e}")
        if status == 401:
            return {"error": "Authentication expired. Please re-authenticate.", "code": 401}
        if status == 403:
            return {"error": "Insufficient permissions for this calendar operation.", "code": 403}
        if status == 404:
            return {"error": "Calendar event not found.", "code": 404}
        if status == 429:
            return {"error": "Rate limited by Google Calendar. Please try again shortly.", "code": 429}
        return {"error": f"Calendar API error: {str(e)}", "code": status}

    def get_updated_credentials(self) -> dict | None:
        """Return refreshed token data if credentials were refreshed."""
        if self.credentials.token != self.credentials.token:
            return {
                "access_token": self.credentials.token,
                "refresh_token": self.credentials.refresh_token,
                "expiry": self.credentials.expiry.isoformat() if self.credentials.expiry else None,
            }
        return None

    def list_events(
        self,
        time_min: str | None = None,
        time_max: str | None = None,
        max_results: int = 20,
        calendar_id: str = "primary",
    ) -> dict[str, Any]:
        """List calendar events within a time range."""
        try:
            if not time_min:
                time_min = datetime.datetime.utcnow().isoformat() + "Z"
            if not time_max:
                # Default to 7 days from now
                time_max = (datetime.datetime.utcnow() + datetime.timedelta(days=7)).isoformat() + "Z"

            # Ensure timezone suffix
            if not time_min.endswith("Z") and "+" not in time_min:
                time_min += "Z"
            if not time_max.endswith("Z") and "+" not in time_max:
                time_max += "Z"

            result = (
                self.service.events()
                .list(
                    calendarId=calendar_id,
                    timeMin=time_min,
                    timeMax=time_max,
                    maxResults=max_results,
                    singleEvents=True,
                    orderBy="startTime",
                )
                .execute()
            )

            events = []
            for event in result.get("items", []):
                events.append(_format_event(event))

            return {"events": events, "count": len(events)}

        except HttpError as e:
            return self._handle_error(e, "list_events")

    def create_event(
        self,
        summary: str,
        start_time: str,
        end_time: str,
        description: str = "",
        attendees: list[str] | None = None,
        location: str = "",
        calendar_id: str = "primary",
    ) -> dict[str, Any]:
        """Create a new calendar event."""
        try:
            event_body: dict[str, Any] = {
                "summary": summary,
                "description": description,
                "start": _parse_datetime(start_time),
                "end": _parse_datetime(end_time),
            }
            if location:
                event_body["location"] = location
            if attendees:
                event_body["attendees"] = [{"email": email} for email in attendees]

            result = (
                self.service.events()
                .insert(calendarId=calendar_id, body=event_body, sendUpdates="all")
                .execute()
            )

            return {"event": _format_event(result), "status": "created"}

        except HttpError as e:
            return self._handle_error(e, "create_event")

    def update_event(
        self,
        event_id: str,
        updates: dict[str, Any],
        calendar_id: str = "primary",
    ) -> dict[str, Any]:
        """Update an existing calendar event."""
        try:
            # Fetch current event first
            event = self.service.events().get(calendarId=calendar_id, eventId=event_id).execute()

            if "summary" in updates:
                event["summary"] = updates["summary"]
            if "description" in updates:
                event["description"] = updates["description"]
            if "start_time" in updates:
                event["start"] = _parse_datetime(updates["start_time"])
            if "end_time" in updates:
                event["end"] = _parse_datetime(updates["end_time"])
            if "location" in updates:
                event["location"] = updates["location"]
            if "attendees" in updates:
                event["attendees"] = [{"email": email} for email in updates["attendees"]]

            result = (
                self.service.events()
                .update(calendarId=calendar_id, eventId=event_id, body=event, sendUpdates="all")
                .execute()
            )

            return {"event": _format_event(result), "status": "updated"}

        except HttpError as e:
            return self._handle_error(e, "update_event")

    def delete_event(self, event_id: str, calendar_id: str = "primary") -> dict[str, Any]:
        """Delete a calendar event."""
        try:
            self.service.events().delete(
                calendarId=calendar_id, eventId=event_id, sendUpdates="all"
            ).execute()
            return {"status": "deleted", "event_id": event_id}

        except HttpError as e:
            return self._handle_error(e, "delete_event")

    def find_free_slots(
        self,
        time_min: str,
        time_max: str,
        duration_minutes: int = 30,
        calendar_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Find free time slots across one or more calendars using FreeBusy API."""
        try:
            if not calendar_ids:
                calendar_ids = ["primary"]

            if not time_min.endswith("Z") and "+" not in time_min:
                time_min += "Z"
            if not time_max.endswith("Z") and "+" not in time_max:
                time_max += "Z"

            body = {
                "timeMin": time_min,
                "timeMax": time_max,
                "items": [{"id": cid} for cid in calendar_ids],
            }

            result = self.service.freebusy().query(body=body).execute()

            # Collect all busy intervals across calendars
            all_busy = []
            for cal_id in calendar_ids:
                cal_data = result.get("calendars", {}).get(cal_id, {})
                for busy in cal_data.get("busy", []):
                    all_busy.append((busy["start"], busy["end"]))

            # Sort busy intervals
            all_busy.sort(key=lambda x: x[0])

            # Find free slots
            free_slots = []
            current = datetime.datetime.fromisoformat(time_min.replace("Z", "+00:00"))
            end_boundary = datetime.datetime.fromisoformat(time_max.replace("Z", "+00:00"))
            duration = datetime.timedelta(minutes=duration_minutes)

            for busy_start_str, busy_end_str in all_busy:
                busy_start = datetime.datetime.fromisoformat(busy_start_str.replace("Z", "+00:00"))
                busy_end = datetime.datetime.fromisoformat(busy_end_str.replace("Z", "+00:00"))

                if busy_start > current and (busy_start - current) >= duration:
                    free_slots.append({
                        "start": current.isoformat(),
                        "end": busy_start.isoformat(),
                    })
                if busy_end > current:
                    current = busy_end

            # Check remaining time after last busy period
            if (end_boundary - current) >= duration:
                free_slots.append({
                    "start": current.isoformat(),
                    "end": end_boundary.isoformat(),
                })

            return {"free_slots": free_slots, "count": len(free_slots)}

        except HttpError as e:
            return self._handle_error(e, "find_free_slots")


def _parse_datetime(dt_string: str) -> dict:
    """Convert datetime string to Google Calendar format."""
    # If it looks like a date-only string
    if len(dt_string) == 10:
        return {"date": dt_string}
    return {"dateTime": dt_string, "timeZone": "UTC"}


def _format_event(event: dict) -> dict:
    """Format a Google Calendar event into a clean dict."""
    start = event.get("start", {})
    end = event.get("end", {})
    return {
        "id": event.get("id", ""),
        "summary": event.get("summary", "(No title)"),
        "description": event.get("description", ""),
        "start": start.get("dateTime", start.get("date", "")),
        "end": end.get("dateTime", end.get("date", "")),
        "location": event.get("location", ""),
        "attendees": [
            {"email": a.get("email", ""), "status": a.get("responseStatus", "")}
            for a in event.get("attendees", [])
        ],
        "status": event.get("status", ""),
        "html_link": event.get("htmlLink", ""),
    }
