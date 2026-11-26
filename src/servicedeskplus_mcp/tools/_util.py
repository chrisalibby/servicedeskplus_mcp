"""Shared helpers for ServiceDesk Plus tool modules."""

import json
import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from ..client import SDPClient
from ..config import settings

_CDATA_RE = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.DOTALL)


def strip_cdata(text: str) -> str:
    text = _CDATA_RE.sub(r"\1", text)
    return text.replace("<![CDATA[", "").replace("]]>", "")


def date_to_epoch_ms(date_str: str, end_of_day: bool = False) -> str:
    """Convert a date to an epoch-ms string in the SDP instance's timezone (SDP_TIMEZONE).

    Accepts YYYY-MM-DD, an ISO datetime, or an epoch-ms string (passed through).
    A bare date maps to 00:00:00 local, or 23:59:59 local when end_of_day is set.
    """
    if date_str.isdigit():
        return date_str
    dt = datetime.fromisoformat(date_str)
    if end_of_day and len(date_str) == 10:
        dt = dt.replace(hour=23, minute=59, second=59)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(settings.SDP_TIMEZONE))
    return str(int(dt.timestamp() * 1000))


def and_criteria(filters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # SDP rejects multi-criteria arrays ("Invalid Input") unless every criterion after
    # the first carries a logical_operator.
    return [f if i == 0 else {"logical_operator": "AND", **f} for i, f in enumerate(filters)]


def normalize_id(value: str) -> str:
    match = re.search(r"\d+", value)
    return match.group() if match else value


async def resolve_ref(
    client: SDPClient,
    path: str,
    plural_key: str,
    value: str,
    name_field: str = "name",
) -> dict[str, Any]:
    """Resolve a name or numeric ID to {"id": ...}; returns {"error": ...} on failure."""
    if value.isdigit():
        return {"id": value}
    for condition in ("is", "contains"):
        list_info = {
            "row_count": 25,
            "search_criteria": [
                {"field": name_field, "condition": condition, "value": value}
            ],
        }
        result = await client.get(
            path, params={"input_data": json.dumps({"list_info": list_info})}
        )
        if "error" in result:
            return {"error": f"Lookup on {path} failed: {result['error']}"}
        rows = [
            r
            for r in result.get(plural_key, [])
            if value.lower() in str(r.get(name_field, "")).lower()
        ]
        exact = [r for r in rows if str(r.get(name_field, "")).lower() == value.lower()]
        if len(exact) == 1:
            return {"id": exact[0]["id"]}
        if condition == "contains" and rows:
            if len(rows) == 1:
                return {"id": rows[0]["id"]}
            names = ", ".join(str(r.get(name_field, "?")) for r in rows[:10])
            return {
                "error": f"Ambiguous match for '{value}' on {path} — close matches: {names}"
            }
    return {"error": f"No match found for '{value}' on {path}"}


async def technician_ref(value: str, client: SDPClient | None = None) -> dict[str, Any]:
    """Resolve a technician given as numeric ID, email, or display name."""
    value = value.strip()
    if value.isdigit():
        return {"id": value}
    if "@" not in value:
        return {"name": value}
    if client is None:
        async with SDPClient() as c:
            return await technician_ref(value, c)
    return await resolve_ref(client, "/technicians", "technicians", value, name_field="email_id")
