"""Tests for preventive maintenance (request_maintenances) tools."""

import httpx
import respx

from .conftest import BASE, decode_body, decode_get_params, get_tool

_PM = {
    "id": "42",
    "name": "Patch check",
    "subject": "Check patches",
    "maintenancestate": "1",
    "scheduler": {
        "schedule_name": "ScheduledRequest_42_1",
        "frequency": "weekly",
        "repeat_every": 1,
        "weekly": {"days_of_week": [3]},
        "start_time": {"value": "1762261200000"},
        "repeat_end": {"never": True},
        "next_schedule_time": "12/08/2026 08:00 AM",
        "previous_schedule_time": "12/01/2026 08:00 AM",
    },
}

_REQ = {
    "requester": "me@example.com",
    "category": "Servers",
    "subcategory": "File Shares",
}


@respx.mock
async def test_list_summary_and_state_filter() -> None:
    route = respx.get(f"{BASE}/request_maintenances").mock(
        return_value=httpx.Response(
            200, json={"request_maintenances": [_PM], "list_info": {"total_count": 1}}
        )
    )
    result = await get_tool("list_maintenance_schedules").fn(search="patch", state="suspended")
    crit = decode_get_params(route.calls[0])["list_info"]["search_criteria"]
    assert crit[0] == {"field": "name", "condition": "contains", "value": "patch"}
    assert crit[1]["field"] == "maintenancestate" and crit[1]["value"] == "0"
    row = result["schedules"][0]
    assert row["enabled"] is True
    assert row["frequency"] == "weekly"
    assert row["next_run"] == "12/08/2026 08:00 AM"


async def test_list_bad_state() -> None:
    result = await get_tool("list_maintenance_schedules").fn(state="paused")
    assert "state" in result["error"]


@respx.mock
async def test_create_weekly_body() -> None:
    route = respx.post(f"{BASE}/request_maintenances").mock(
        return_value=httpx.Response(200, json={"request_maintenance": _PM})
    )
    await get_tool("create_maintenance_schedule").fn(
        name="Patch check", subject="Check patches", frequency="weekly",
        start="2030-01-07 08:00", days_of_week="Monday, thu", priority="Low", **_REQ,
    )
    body = decode_body(route.calls[0])["request_maintenance"]
    assert body["template"] == {"name": "Default Request"}
    assert body["requester"] == {"email_id": "me@example.com"}
    assert body["category"] == {"name": "Servers"}
    assert body["priority"] == {"name": "Low"}
    sched = body["scheduler"]
    assert sched["schedule_name"] == "Patch check"
    assert sched["weekly"] == {"days_of_week": [2, 5]}
    assert sched["repeat_end"] == {"never": True}
    assert sched["start_time"]["value"].isdigit()


@respx.mock
async def test_create_yearly_with_end() -> None:
    route = respx.post(f"{BASE}/request_maintenances").mock(
        return_value=httpx.Response(200, json={"request_maintenance": _PM})
    )
    await get_tool("create_maintenance_schedule").fn(
        name="n", subject="s", frequency="yearly", start="2030-01-01",
        days_of_month="1", months="April, October", occurrences=4, **_REQ,
    )
    sched = decode_body(route.calls[0])["request_maintenance"]["scheduler"]
    assert sched["yearly"] == {"days_of_month": [1], "months_of_year": [3, 9]}
    assert sched["repeat_end"] == {"after_occurrences": 4}


async def test_create_validation_errors() -> None:
    tool = get_tool("create_maintenance_schedule")
    base = {"name": "n", "subject": "s", "start": "2030-01-01", **_REQ}
    assert "frequency" in (await tool.fn(frequency="hourly", **base))["error"]
    assert "days_of_week" in (await tool.fn(frequency="weekly", **base))["error"]
    assert "weekday" in (await tool.fn(frequency="weekly", days_of_week="Funday", **base))[
        "error"
    ]
    assert "between" in (await tool.fn(frequency="monthly", days_of_month="32", **base))[
        "error"
    ]
    assert "months" in (await tool.fn(frequency="yearly", days_of_month="1", **base))["error"]


@respx.mock
async def test_create_once_has_no_repeat() -> None:
    route = respx.post(f"{BASE}/request_maintenances").mock(
        return_value=httpx.Response(200, json={"request_maintenance": _PM})
    )
    await get_tool("create_maintenance_schedule").fn(
        name="n", subject="s", frequency="once", start="2030-01-01", **_REQ
    )
    sched = decode_body(route.calls[0])["request_maintenance"]["scheduler"]
    assert set(sched) == {"schedule_name", "frequency", "start_time"}


@respx.mock
async def test_update_schedule_merges_existing() -> None:
    respx.get(f"{BASE}/request_maintenances/42").mock(
        return_value=httpx.Response(200, json={"request_maintenance": _PM})
    )
    route = respx.put(f"{BASE}/request_maintenances/42").mock(
        return_value=httpx.Response(200, json={"request_maintenance": _PM})
    )
    await get_tool("update_maintenance_schedule").fn(schedule_id="42", end_date="2031-01-01")
    sched = decode_body(route.calls[0])["request_maintenance"]["scheduler"]
    assert sched["schedule_name"] == "ScheduledRequest_42_1"
    assert sched["start_time"] == {"value": "1762261200000"}
    assert sched["weekly"] == {"days_of_week": [3]}
    assert sched["repeat_end"]["on"]["value"].isdigit()


@respx.mock
async def test_update_request_fields_only_skips_get() -> None:
    get = respx.get(f"{BASE}/request_maintenances/42")
    route = respx.put(f"{BASE}/request_maintenances/42").mock(
        return_value=httpx.Response(200, json={"request_maintenance": _PM})
    )
    await get_tool("update_maintenance_schedule").fn(schedule_id="42", subject="New")
    assert not get.called
    assert decode_body(route.calls[0]) == {"request_maintenance": {"subject": "New"}}


async def test_update_nothing() -> None:
    result = await get_tool("update_maintenance_schedule").fn(schedule_id="42")
    assert result["error"] == "Nothing to update"


@respx.mock
async def test_suspend_enable_delete_run() -> None:
    s = respx.put(f"{BASE}/request_maintenances/42/_suspend").mock(
        return_value=httpx.Response(200, json={})
    )
    e = respx.put(f"{BASE}/request_maintenances/42/_enable").mock(
        return_value=httpx.Response(200, json={})
    )
    d = respx.delete(f"{BASE}/request_maintenances/42").mock(
        return_value=httpx.Response(200, json={})
    )
    r = respx.get(f"{BASE}/request_maintenances/42/_execute_now").mock(
        return_value=httpx.Response(200, json={})
    )
    await get_tool("suspend_maintenance_schedule").fn(schedule_id="42")
    await get_tool("enable_maintenance_schedule").fn(schedule_id="42")
    await get_tool("delete_maintenance_schedule").fn(schedule_id="42")
    await get_tool("run_maintenance_schedule_now").fn(schedule_id="42")
    assert s.called and e.called and d.called and r.called
    assert s.calls[0].request.content == b""
