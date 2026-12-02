"""Preventive maintenance tools for ServiceDesk Plus: scheduled requests
(/request_maintenances) that SDP raises on a recurring schedule."""

import json
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP

from ..client import get_client
from ._util import and_criteria, date_to_epoch_ms, technician_ref

_FREQUENCIES = ("once", "daily", "weekly", "monthly", "yearly")

# SDP numbers weekdays from 1 = Sunday and months from 0 = January.
_WEEKDAYS = {
    d: i + 1
    for i, d in enumerate(
        ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")
    )
}
_MONTHS = {
    m: i
    for i, m in enumerate(
        (
            "january", "february", "march", "april", "may", "june", "july", "august",
            "september", "october", "november", "december",
        )
    )
}

Frequency = Annotated[str, "once, daily, weekly, monthly or yearly"]
Start = Annotated[str, "First run, 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM' (instance timezone)"]
RepeatEvery = Annotated[int, "Interval: every N days/weeks/months/years"]
DaysOfWeek = Annotated[str, "Weekly: comma-separated day names, e.g. 'Monday, Thursday'"]
DaysOfMonth = Annotated[str, "Monthly/yearly: comma-separated days of the month, e.g. '1, 15'"]
Months = Annotated[str, "Yearly: comma-separated month names, e.g. 'January, July'"]
EndDate = Annotated[str, "Stop repeating after this date (YYYY-MM-DD)"]
Occurrences = Annotated[int, "Stop after this many runs (0 = no limit)"]


def _names(value: str, table: dict[str, int], label: str) -> list[int] | str:
    out: list[int] = []
    for part in (p.strip().lower() for p in value.split(",")):
        if not part:
            continue
        match = [v for k, v in table.items() if k.startswith(part[:3])]
        if len(part) < 3 or len(match) != 1:
            return f"Unknown {label}: {part!r}"
        out.append(match[0])
    return out


def _days(value: str) -> list[int] | str:
    try:
        days = [int(p) for p in value.split(",") if p.strip()]
    except ValueError:
        return f"days_of_month must be numbers: {value!r}"
    if any(d < 1 or d > 31 for d in days):
        return "days_of_month must be between 1 and 31"
    return days


def _scheduler(
    existing: dict[str, Any],
    frequency: str,
    start: str,
    repeat_every: int,
    days_of_week: str,
    days_of_month: str,
    months: str,
    end_date: str,
    occurrences: int,
) -> dict[str, Any]:
    """Build a full scheduler object, filling unset parts from an existing one."""
    freq = (frequency or existing.get("frequency") or "").lower()
    if freq not in _FREQUENCIES:
        return {"error": f"frequency must be one of {', '.join(_FREQUENCIES)}"}
    start_ms = date_to_epoch_ms(start) if start else (existing.get("start_time") or {}).get(
        "value"
    )
    if not start_ms:
        return {"error": "start is required"}
    sched: dict[str, Any] = {
        "schedule_name": existing.get("schedule_name") or "MCP schedule",
        "frequency": freq,
        "start_time": {"value": start_ms},
    }
    if freq == "once":
        return sched
    old_block = existing.get(freq) or {}
    sched["repeat_every"] = repeat_every or existing.get("repeat_every") or 1
    if freq == "weekly":
        dow = _names(days_of_week, _WEEKDAYS, "weekday") if days_of_week else None
        if isinstance(dow, str):
            return {"error": dow}
        dow = dow or old_block.get("days_of_week")
        if not dow:
            return {"error": "weekly schedules need days_of_week"}
        sched["weekly"] = {"days_of_week": dow}
    if freq in ("monthly", "yearly"):
        dom = _days(days_of_month) if days_of_month else None
        if isinstance(dom, str):
            return {"error": dom}
        dom = dom or old_block.get("days_of_month")
        if not dom:
            return {"error": f"{freq} schedules need days_of_month"}
        block: dict[str, Any] = {"days_of_month": dom}
        if freq == "yearly":
            moy = _names(months, _MONTHS, "month") if months else None
            if isinstance(moy, str):
                return {"error": moy}
            moy = moy or old_block.get("months_of_year")
            if not moy:
                return {"error": "yearly schedules need months"}
            block["months_of_year"] = moy
        sched[freq] = block
    if end_date:
        sched["repeat_end"] = {"on": {"value": date_to_epoch_ms(end_date, end_of_day=True)}}
    elif occurrences:
        sched["repeat_end"] = {"after_occurrences": occurrences}
    else:
        old_end = existing.get("repeat_end") or {}
        if old_end.get("on"):
            sched["repeat_end"] = {"on": {"value": old_end["on"]["value"]}}
        elif old_end.get("after_occurrences"):
            sched["repeat_end"] = {"after_occurrences": old_end["after_occurrences"]}
        else:
            sched["repeat_end"] = {"never": True}
    return sched


def _summary(m: dict[str, Any]) -> dict[str, Any]:
    s = m.get("scheduler") or {}
    out = {
        "id": m.get("id"),
        "name": m.get("name"),
        "subject": m.get("subject"),
        "enabled": str(m.get("maintenancestate")) == "1",
        "frequency": s.get("frequency"),
        "repeat_every": s.get("repeat_every"),
        "next_run": s.get("next_schedule_time"),
        "last_run": s.get("previous_schedule_time"),
    }
    return {k: v for k, v in out.items() if v not in (None, "", "N/A", "-")}


def _person(value: str) -> dict[str, str]:
    if "@" in value:
        return {"email_id": value}
    return {"id": value} if value.isdigit() else {"name": value}


async def _request_fields(**fields: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in ("name", "subject", "description"):
        if fields.get(key):
            out[key] = fields[key]
    for key in ("template", "category", "subcategory", "item", "priority", "group", "site"):
        value = fields.get(key)
        if value:
            out[key] = {"id": value} if value.isdigit() else {"name": value}
    if fields.get("requester"):
        out["requester"] = _person(fields["requester"])
    if fields.get("technician"):
        out["technician"] = await technician_ref(fields["technician"])
    return out


def register(app: FastMCP) -> None:
    @app.tool()
    async def list_maintenance_schedules(
        search: Annotated[str, "Text the schedule name contains"] = "",
        subject: Annotated[str, "Text the request subject contains"] = "",
        state: Annotated[str, "'enabled' or 'suspended'"] = "",
        full_details: Annotated[bool, "Return SDP's full records instead of a summary"] = False,
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 100,
    ) -> dict[str, Any]:
        """List preventive maintenance schedules (recurring requests) with next run times."""
        filters: list[dict[str, Any]] = []
        if search:
            filters.append({"field": "name", "condition": "contains", "value": search})
        if subject:
            filters.append({"field": "subject", "condition": "contains", "value": subject})
        if state:
            if state not in ("enabled", "suspended"):
                return {"error": "state must be 'enabled' or 'suspended'"}
            value = "1" if state == "enabled" else "0"
            filters.append({"field": "maintenancestate", "condition": "is", "value": value})
        list_info: dict[str, Any] = {
            "start_index": (page - 1) * page_size + 1,
            "row_count": page_size,
            "get_total_count": True,
        }
        if filters:
            list_info["search_criteria"] = and_criteria(filters)
        params = {"input_data": json.dumps({"list_info": list_info})}
        async with get_client() as c:
            result = await c.get("/request_maintenances", params=params)
        if "error" in result or full_details:
            return result
        info = result.get("list_info") or {}
        return {
            "schedules": [_summary(m) for m in result.get("request_maintenances", [])],
            "total_count": info.get("total_count"),
            "has_more_rows": info.get("has_more_rows"),
        }

    @app.tool()
    async def get_maintenance_schedule(
        schedule_id: Annotated[str, "Maintenance schedule ID"],
    ) -> dict[str, Any]:
        """Get one preventive maintenance schedule: the request it raises and its schedule."""
        async with get_client() as c:
            return await c.get(f"/request_maintenances/{schedule_id}")

    @app.tool()
    async def create_maintenance_schedule(
        name: Annotated[str, "Schedule name"],
        subject: Annotated[str, "Subject of the request it raises"],
        frequency: Frequency,
        start: Start,
        requester: Annotated[str, "Requester email, name or ID"],
        category: Annotated[str, "Category name or ID"],
        subcategory: Annotated[str, "Subcategory name or ID"],
        description: Annotated[str, "Request description (HTML allowed)"] = "",
        item: Annotated[str, "Item name or ID"] = "",
        priority: Annotated[str, "Priority name or ID"] = "",
        group: Annotated[str, "Support group name or ID"] = "",
        technician: Annotated[str, "Technician email, name or ID"] = "",
        site: Annotated[str, "Site name or ID"] = "",
        template: Annotated[str, "Request template name or ID"] = "Default Request",
        repeat_every: RepeatEvery = 1,
        days_of_week: DaysOfWeek = "",
        days_of_month: DaysOfMonth = "",
        months: Months = "",
        end_date: EndDate = "",
        occurrences: Occurrences = 0,
    ) -> dict[str, Any]:
        """Create a preventive maintenance schedule that raises a request on a recurring
        schedule. Monthly schedules use days of the month; SDP's API doesn't accept
        'first Monday'-style rules."""
        sched = _scheduler(
            {"schedule_name": name}, frequency, start, repeat_every, days_of_week,
            days_of_month, months, end_date, occurrences,
        )
        if "error" in sched:
            return sched
        body = await _request_fields(
            name=name, subject=subject, description=description, requester=requester,
            category=category, subcategory=subcategory, item=item, priority=priority,
            group=group, technician=technician, site=site, template=template,
        )
        if "error" in body.get("technician", {}):
            return body["technician"]
        body["scheduler"] = sched
        async with get_client() as c:
            return await c.post("/request_maintenances", {"request_maintenance": body})

    @app.tool()
    async def update_maintenance_schedule(
        schedule_id: Annotated[str, "Maintenance schedule ID"],
        name: Annotated[str, "Schedule name"] = "",
        subject: Annotated[str, "Request subject"] = "",
        description: Annotated[str, "Request description"] = "",
        requester: Annotated[str, "Requester email, name or ID"] = "",
        category: Annotated[str, "Category name or ID"] = "",
        subcategory: Annotated[str, "Subcategory name or ID"] = "",
        item: Annotated[str, "Item name or ID"] = "",
        priority: Annotated[str, "Priority name or ID"] = "",
        group: Annotated[str, "Support group name or ID"] = "",
        technician: Annotated[str, "Technician email, name or ID"] = "",
        frequency: Annotated[str, "New frequency: once, daily, weekly, monthly, yearly"] = "",
        start: Annotated[str, "New first run, 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM'"] = "",
        repeat_every: Annotated[int, "New interval (0 = keep)"] = 0,
        days_of_week: DaysOfWeek = "",
        days_of_month: DaysOfMonth = "",
        months: Months = "",
        end_date: EndDate = "",
        occurrences: Occurrences = 0,
    ) -> dict[str, Any]:
        """Update a preventive maintenance schedule's request fields or timing. Schedule
        parts you don't pass keep their current values."""
        body = await _request_fields(
            name=name, subject=subject, description=description, requester=requester,
            category=category, subcategory=subcategory, item=item, priority=priority,
            group=group, technician=technician,
        )
        if "error" in body.get("technician", {}):
            return body["technician"]
        async with get_client() as c:
            if any((frequency, start, repeat_every, days_of_week, days_of_month, months,
                    end_date, occurrences)):
                current = await c.get(f"/request_maintenances/{schedule_id}")
                if "error" in current:
                    return current
                existing = (current.get("request_maintenance") or {}).get("scheduler") or {}
                sched = _scheduler(
                    existing, frequency, start, repeat_every, days_of_week, days_of_month,
                    months, end_date, occurrences,
                )
                if "error" in sched:
                    return sched
                body["scheduler"] = sched
            if not body:
                return {"error": "Nothing to update"}
            return await c.put(
                f"/request_maintenances/{schedule_id}", {"request_maintenance": body}
            )

    @app.tool()
    async def suspend_maintenance_schedule(
        schedule_id: Annotated[str, "Maintenance schedule ID"],
    ) -> dict[str, Any]:
        """Suspend a preventive maintenance schedule so it stops raising requests."""
        async with get_client() as c:
            return await c.put(f"/request_maintenances/{schedule_id}/_suspend")

    @app.tool()
    async def enable_maintenance_schedule(
        schedule_id: Annotated[str, "Maintenance schedule ID"],
    ) -> dict[str, Any]:
        """Re-enable a suspended preventive maintenance schedule."""
        async with get_client() as c:
            return await c.put(f"/request_maintenances/{schedule_id}/_enable")

    @app.tool()
    async def delete_maintenance_schedule(
        schedule_id: Annotated[str, "Maintenance schedule ID"],
    ) -> dict[str, Any]:
        """Permanently delete a preventive maintenance schedule (requests it already raised
        are kept)."""
        async with get_client() as c:
            return await c.delete(f"/request_maintenances/{schedule_id}")

    @app.tool()
    async def run_maintenance_schedule_now(
        schedule_id: Annotated[str, "Maintenance schedule ID"],
    ) -> dict[str, Any]:
        """Raise the schedule's request immediately, outside its normal schedule. This
        creates a real request (and its notifications)."""
        async with get_client() as c:
            return await c.get(f"/request_maintenances/{schedule_id}/_execute_now")
