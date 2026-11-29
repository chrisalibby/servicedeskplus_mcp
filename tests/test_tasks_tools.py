"""Tests for the cross-module task tools and the new request tools."""

import httpx
import respx

from .conftest import BASE, decode_body, decode_get_params, get_tool

_TECH = {"technicians": [{"id": "77", "email_id": "jane@example.com"}]}


@respx.mock
async def test_list_tasks_filters_combine() -> None:
    route = respx.get(f"{BASE}/tasks").mock(return_value=httpx.Response(200, json={"tasks": []}))
    await get_tool("list_tasks").fn(owner="jane@example.com", status="Open", search="VPN")
    li = decode_get_params(route.calls[0])["list_info"]
    crit = li["search_criteria"]
    assert crit[0] == {"field": "owner.email_id", "condition": "is", "value": "jane@example.com"}
    assert crit[1]["logical_operator"] == "AND" and crit[1]["field"] == "status.name"
    assert crit[2]["field"] == "title"
    assert li["start_index"] == 1


@respx.mock
async def test_list_tasks_owner_name_and_paging() -> None:
    route = respx.get(f"{BASE}/tasks").mock(return_value=httpx.Response(200, json={"tasks": []}))
    await get_tool("list_tasks").fn(owner="Jane Smith", page=3, page_size=10)
    li = decode_get_params(route.calls[0])["list_info"]
    assert li["search_criteria"][0]["field"] == "owner.name"
    assert li["start_index"] == 21


@respx.mock
async def test_get_task_standalone_and_parented() -> None:
    a = respx.get(f"{BASE}/tasks/5").mock(return_value=httpx.Response(200, json={"task": {}}))
    b = respx.get(f"{BASE}/requests/12/tasks/5").mock(
        return_value=httpx.Response(200, json={"task": {}})
    )
    await get_tool("get_task").fn(task_id="5")
    await get_tool("get_task").fn(task_id="5", parent_module="Request", parent_id="RE-12")
    assert a.called and b.called


async def test_task_tools_validate_parent() -> None:
    r = await get_tool("get_task").fn(task_id="5", parent_module="incident", parent_id="1")
    assert "Unknown parent_module" in r["error"]
    r = await get_tool("close_task").fn(task_id="5", parent_module="request")
    assert "parent_id is required" in r["error"]
    r = await get_tool("list_task_dependencies").fn(parent_module="", parent_id="")
    assert "Task dependencies" in r["error"]


@respx.mock
async def test_create_task_full_payload() -> None:
    respx.get(f"{BASE}/technicians").mock(return_value=httpx.Response(200, json=_TECH))
    route = respx.post(f"{BASE}/changes/9/tasks").mock(
        return_value=httpx.Response(200, json={"task": {"id": "1"}})
    )
    await get_tool("create_task").fn(
        title="Patch", parent_module="change", parent_id="9", owner="jane@example.com",
        group="Network", priority="4", task_type="Implementation", scheduled_end="2026-12-05",
        estimated_hours=1.5, stage_id="1", description="<![CDATA[<b>x</b>]]>",
    )
    task = decode_body(route.calls[0])["task"]
    assert task["owner"] == {"id": "77"}
    assert task["group"] == {"name": "Network"}
    assert task["priority"] == {"id": "4"}
    assert task["type"] == {"name": "Implementation"}
    assert task["estimated_effort"] == {"days": "0", "hours": "1", "minutes": "30"}
    assert task["stage"] == {"id": "1"}
    assert task["description"] == "<b>x</b>"
    assert task["scheduled_end_time"]["value"] == "1796515199000"


@respx.mock
async def test_update_task_requires_a_field_and_sends_progress() -> None:
    r = await get_tool("update_task").fn(task_id="5")
    assert "Nothing to update" in r["error"]
    route = respx.put(f"{BASE}/projects/3/tasks/5").mock(
        return_value=httpx.Response(200, json={"task": {}})
    )
    await get_tool("update_task").fn(
        task_id="5", parent_module="project", parent_id="3", status="Closed",
        percentage_completion=0,
    )
    assert decode_body(route.calls[0])["task"] == {
        "status": {"name": "Closed"}, "percentage_completion": 0
    }


@respx.mock
async def test_close_and_trigger_are_bodyless() -> None:
    c = respx.put(f"{BASE}/requests/12/tasks/5/_close").mock(
        return_value=httpx.Response(200, json={"task": {}})
    )
    t = respx.put(f"{BASE}/tasks/5/_trigger").mock(
        return_value=httpx.Response(200, json={"task": {}})
    )
    await get_tool("close_task").fn(task_id="5", parent_module="request", parent_id="12")
    await get_tool("trigger_task").fn(task_id="5")
    assert c.calls[0].request.content == b""
    assert t.calls[0].request.content == b""


@respx.mock
async def test_assign_and_mark_task() -> None:
    a = respx.put(f"{BASE}/requests/12/tasks/5/_assign").mock(
        return_value=httpx.Response(200, json={"task": {}})
    )
    m = respx.put(f"{BASE}/requests/12/tasks/5/_mark").mock(
        return_value=httpx.Response(200, json={"task": {}})
    )
    p = {"parent_module": "request", "parent_id": "12"}
    await get_tool("assign_task").fn(task_id="5", owner="Jane Smith", group="301", **p)
    await get_tool("assign_task").fn(task_id="5", owner="8", mark_only=True, **p)
    assert decode_body(a.calls[0])["task"] == {
        "owner": {"name": "Jane Smith"}, "group": {"id": "301"}
    }
    assert decode_body(m.calls[0])["task"] == {"marked_owner": {"id": "8"}}
    r = await get_tool("assign_task").fn(task_id="5", **p)
    assert "Pass owner" in r["error"]


@respx.mock
async def test_task_dependencies() -> None:
    add = respx.post(f"{BASE}/problems/4/task_dependencies").mock(
        return_value=httpx.Response(200, json={"task_dependency": {"id": "9"}})
    )
    rm = respx.delete(f"{BASE}/problems/4/task_dependencies/9").mock(
        return_value=httpx.Response(200, json={})
    )
    p = {"parent_module": "problem", "parent_id": "4"}
    await get_tool("add_task_dependency").fn(parent_task_id="1", child_task_id="2", **p)
    await get_tool("remove_task_dependency").fn(dependency_id="9", **p)
    assert decode_body(add.calls[0]) == {
        "task_dependency": {"parent_task": {"id": "1"}, "child_task": {"id": "2"}}
    }
    assert rm.called


@respx.mock
async def test_task_attachments() -> None:
    respx.get(f"{BASE}/requests/12/tasks/5").mock(
        return_value=httpx.Response(200, json={"task": {"attachments": [{"id": "a1"}]}})
    )
    std = respx.get(f"{BASE}/tasks/5/attachments").mock(
        return_value=httpx.Response(200, json={"attachments": []})
    )
    dl = respx.get(f"{BASE}/tasks/5/attachments/a1/_download").mock(
        return_value=httpx.Response(200, content=b"hi")
    )
    r = await get_tool("list_task_attachments").fn(
        task_id="5", parent_module="request", parent_id="12"
    )
    assert r == {"attachments": [{"id": "a1"}]}
    await get_tool("list_task_attachments").fn(task_id="5")
    assert std.called
    r = await get_tool("get_task_attachment_content").fn(task_id="5", attachment_id="a1")
    assert r == {"size": 2, "content_base64": "aGk="}
    assert dl.called


@respx.mock
async def test_list_requests_view() -> None:
    route = respx.get(f"{BASE}/requests").mock(
        return_value=httpx.Response(200, json={"requests": []})
    )
    await get_tool("list_requests").fn(view="Open_User", status="Open")
    li = decode_get_params(route.calls[0])["list_info"]
    assert li["filter_by"] == {"name": "Open_User"}
    assert li["search_criteria"][0]["field"] == "status.name"


@respx.mock
async def test_restore_and_purge_request() -> None:
    r = respx.put(f"{BASE}/requests/7/restore_from_trash").mock(
        return_value=httpx.Response(200, json={})
    )
    d = respx.delete(f"{BASE}/requests/7").mock(return_value=httpx.Response(200, json={}))
    await get_tool("restore_request").fn(request_id="RE-7")
    await get_tool("purge_request").fn(request_id="7")
    assert r.calls[0].request.content == b""
    assert d.called


@respx.mock
async def test_get_request_associations() -> None:
    respx.get(f"{BASE}/requests/7/problem").mock(
        return_value=httpx.Response(200, json={"problem": [{"id": "1"}]})
    )
    respx.get(f"{BASE}/requests/7/projects").mock(
        return_value=httpx.Response(200, json={"projects": []})
    )
    respx.get(f"{BASE}/requests/7/request_initiated_change").mock(
        return_value=httpx.Response(200, json={"request_initiated_change": []})
    )
    respx.get(f"{BASE}/requests/7/request_caused_by_change").mock(
        return_value=httpx.Response(404, json={"response_status": {"messages": []}})
    )
    r = await get_tool("get_request_associations").fn(request_id="7")
    assert r["problem"] == [{"id": "1"}]
    assert r["projects"] == []
    assert "error" in r["caused_by_changes"]


@respx.mock
async def test_list_request_filters_and_templates() -> None:
    f = respx.get(f"{BASE}/list_view_filters/show_all").mock(
        return_value=httpx.Response(200, json={"show_all": []})
    )
    t = respx.get(f"{BASE}/request_templates").mock(
        return_value=httpx.Response(200, json={"request_templates": []})
    )
    await get_tool("list_request_filters").fn()
    await get_tool("list_request_templates").fn(search="VPN")
    assert decode_get_params(f.calls[0]) == {"show_all": {"module": "request"}}
    assert decode_get_params(t.calls[0])["list_info"]["search_criteria"][0]["value"] == "VPN"


@respx.mock
async def test_create_request_template() -> None:
    route = respx.post(f"{BASE}/requests").mock(
        return_value=httpx.Response(200, json={"request": {}})
    )
    await get_tool("create_request").fn(subject="s", template="PASSWORD_RESET")
    assert decode_body(route.calls[0])["request"]["template"] == {"name": "PASSWORD_RESET"}


@respx.mock
async def test_request_drafts() -> None:
    add = respx.post(f"{BASE}/requests/7/drafts").mock(
        return_value=httpx.Response(200, json={"draft": {"id": "3"}})
    )
    rm = respx.delete(f"{BASE}/requests/7/drafts/3").mock(
        return_value=httpx.Response(200, json={})
    )
    await get_tool("add_request_draft").fn(
        request_id="7", to=["a@example.com"], cc=["b@example.com"], subject="s", description="d"
    )
    await get_tool("delete_request_draft").fn(request_id="7", draft_id="3")
    assert decode_body(add.calls[0])["draft"] == {
        "type": "reply", "to": [{"email_id": "a@example.com"}], "subject": "s",
        "description": "d", "cc": [{"email_id": "b@example.com"}],
    }
    assert rm.called


@respx.mock
async def test_add_request_note_options() -> None:
    route = respx.post(f"{BASE}/requests/7/notes").mock(
        return_value=httpx.Response(200, json={"note": {}})
    )
    await get_tool("add_request_note").fn(
        request_id="7", note_text="n", mark_first_response=True, add_to_linked_requests=True
    )
    note = decode_body(route.calls[0])["note"]
    assert note["mark_first_response"] is True and note["add_to_linked_requests"] is True


@respx.mock
async def test_delete_request_approval_level_removes_approvers() -> None:
    base = f"{BASE}/requests/7/approval_levels"
    respx.get(f"{base}/2/approvals").mock(
        return_value=httpx.Response(200, json={"approvals": [{"id": "10"}, {"id": "11"}]})
    )
    d10 = respx.delete(f"{base}/2/approvals/10").mock(return_value=httpx.Response(200, json={}))
    d11 = respx.delete(f"{base}/2/approvals/11").mock(return_value=httpx.Response(200, json={}))
    level = respx.delete(f"{base}/2").mock(return_value=httpx.Response(403, json={}))
    respx.get(base).mock(return_value=httpx.Response(200, json={"approval_levels": []}))
    r = await get_tool("delete_request_approval_level").fn(request_id="7", level_id="2")
    assert r == {"deleted": True, "removed_approvals": ["10", "11"]}
    assert d10.called and d11.called and not level.called


@respx.mock
async def test_delete_request_approval_level_stops_on_error() -> None:
    base = f"{BASE}/requests/7/approval_levels"
    respx.get(f"{base}/2/approvals").mock(
        return_value=httpx.Response(200, json={"approvals": [{"id": "10"}]})
    )
    respx.delete(f"{base}/2/approvals/10").mock(
        return_value=httpx.Response(403, json={"response_status": {"messages": []}})
    )
    r = await get_tool("delete_request_approval_level").fn(request_id="7", level_id="2")
    assert "error" in r and r["failed_step"] == "delete approval 10"


@respx.mock
async def test_delete_request_approver() -> None:
    route = respx.delete(f"{BASE}/requests/7/approval_levels/2/approvals/10").mock(
        return_value=httpx.Response(200, json={})
    )
    await get_tool("delete_request_approver").fn(request_id="7", level_id="2", approval_id="10")
    assert route.called


@respx.mock
async def test_associate_and_dissociate_project() -> None:
    a = respx.post(f"{BASE}/requests/7/projects").mock(return_value=httpx.Response(200, json={}))
    d = respx.delete(f"{BASE}/requests/7/projects").mock(
        return_value=httpx.Response(200, json={})
    )
    await get_tool("associate_project").fn(request_id="RE-7", project_id="PJ-54")
    await get_tool("dissociate_project").fn(request_id="7", project_id="54")
    body = {"projects": [{"project": {"id": "54"}}]}
    assert decode_body(a.calls[0]) == body
    assert decode_body(d.calls[0]) == body


@respx.mock
async def test_tags() -> None:
    lt = respx.get(f"{BASE}/tags").mock(return_value=httpx.Response(200, json={"tags": []}))
    put = respx.put(f"{BASE}/requests/7/tag").mock(return_value=httpx.Response(200, json={}))
    await get_tool("list_tags").fn(search="vpn")
    await get_tool("add_request_tags").fn(request_id="7", tags=["3", "VPN"])
    assert decode_get_params(lt.calls[0])["list_info"]["search_criteria"][0]["value"] == "vpn"
    assert decode_body(put.calls[0]) == {"tags": [{"id": "3"}, {"name": "VPN"}]}
