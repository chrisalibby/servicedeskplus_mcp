"""Tests for contact (user directory) tools."""

import httpx
import respx

from .conftest import BASE, decode_body, decode_get_params, get_tool

_USER = {
    "id": "501",
    "name": "Jane Doe",
    "email_id": "jdoe@example.com",
    "jobtitle": "Teller",
    "mobile": "555-0100",
    "is_vipuser": False,
    "department": {"id": "9", "name": "Lending"},
    "site": {"id": "3", "name": "Main Branch"},
    "reporting_to": {"id": "7", "name": "Sam Boss", "email_id": "sboss@example.com"},
    "status": "ACTIVE",
}


@respx.mock
async def test_list_contacts_defaults_and_summary() -> None:
    route = respx.get(f"{BASE}/users").mock(
        return_value=httpx.Response(
            200, json={"users": [_USER], "list_info": {"total_count": 1, "has_more_rows": False}}
        )
    )
    result = await get_tool("list_contacts").fn()
    info = decode_get_params(route.calls[0])["list_info"]
    assert info["start_index"] == 1
    assert info["sort_field"] == "name"
    assert "search_criteria" not in info
    contact = result["contacts"][0]
    assert contact["department"] == "Lending"
    assert contact["reporting_to_email"] == "sboss@example.com"
    assert result["total_count"] == 1


@respx.mock
async def test_list_contacts_filters_are_anded() -> None:
    route = respx.get(f"{BASE}/users").mock(
        return_value=httpx.Response(200, json={"users": []})
    )
    await get_tool("list_contacts").fn(
        search="doe", department="Lending", manager_email="sboss@example.com", vip_only=True,
        page=3, page_size=10,
    )
    info = decode_get_params(route.calls[0])["list_info"]
    assert info["start_index"] == 21
    crit = info["search_criteria"]
    assert crit[0] == {"field": "name", "condition": "contains", "value": "doe"}
    assert crit[1]["field"] == "department.name"
    assert crit[2]["field"] == "reporting_to.email_id"
    assert crit[3] == {
        "field": "is_vipuser", "condition": "is", "value": True, "logical_operator": "AND"
    }
    assert all(c.get("logical_operator") == "AND" for c in crit[1:])


@respx.mock
async def test_get_contact_by_id() -> None:
    route = respx.get(f"{BASE}/users/501").mock(
        return_value=httpx.Response(200, json={"user": _USER})
    )
    result = await get_tool("get_contact").fn(contact="501")
    assert route.called
    assert result["user"]["name"] == "Jane Doe"


@respx.mock
async def test_get_contact_by_email_resolves_id() -> None:
    search = respx.get(f"{BASE}/users").mock(
        return_value=httpx.Response(200, json={"users": [_USER]})
    )
    detail = respx.get(f"{BASE}/users/501").mock(
        return_value=httpx.Response(200, json={"user": _USER})
    )
    await get_tool("get_contact").fn(contact="jdoe@example.com")
    crit = decode_get_params(search.calls[0])["list_info"]["search_criteria"]
    assert crit == [{"field": "email_id", "condition": "is", "value": "jdoe@example.com"}]
    assert detail.called


@respx.mock
async def test_get_contact_by_login_ambiguous() -> None:
    respx.get(f"{BASE}/users").mock(
        return_value=httpx.Response(200, json={"users": [_USER, {**_USER, "id": "502"}]})
    )
    result = await get_tool("get_contact").fn(contact="jdoe")
    assert "error" in result
    assert len(result["matches"]) == 2


@respx.mock
async def test_get_contact_not_found() -> None:
    respx.get(f"{BASE}/users").mock(return_value=httpx.Response(200, json={"users": []}))
    result = await get_tool("get_contact").fn(contact="nobody@example.com")
    assert "No contact" in result["error"]


@respx.mock
async def test_create_contact_body() -> None:
    respx.get(f"{BASE}/users").mock(return_value=httpx.Response(200, json={"users": []}))
    route = respx.post(f"{BASE}/users").mock(
        return_value=httpx.Response(200, json={"user": _USER})
    )
    await get_tool("create_contact").fn(
        name="Jane Doe", email="jdoe@example.com", job_title="Teller", department="Lending",
        manager="sboss@example.com", vip=True,
    )
    user = decode_body(route.calls[0])["user"]
    assert user["email_id"] == "jdoe@example.com"
    assert user["jobtitle"] == "Teller"
    assert user["department"] == {"name": "Lending"}
    assert user["reporting_to"] == {"email_id": "sboss@example.com"}
    assert user["is_vipuser"] is True


@respx.mock
async def test_create_contact_refuses_duplicate_email() -> None:
    respx.get(f"{BASE}/users").mock(return_value=httpx.Response(200, json={"users": [_USER]}))
    post = respx.post(f"{BASE}/users")
    result = await get_tool("create_contact").fn(name="Jane Doe", email="jdoe@example.com")
    assert "already exists" in result["error"]
    assert not post.called


async def test_create_contact_rejects_manager_name() -> None:
    result = await get_tool("create_contact").fn(name="Jane Doe", manager="Sam Boss")
    assert "manager" in result["error"]


@respx.mock
async def test_create_contact_manager_id() -> None:
    route = respx.post(f"{BASE}/users").mock(
        return_value=httpx.Response(200, json={"user": _USER})
    )
    await get_tool("create_contact").fn(name="Jane Doe", manager="7", department="9")
    user = decode_body(route.calls[0])["user"]
    assert user["reporting_to"] == {"id": "7"}
    assert user["department"] == {"id": "9"}


@respx.mock
async def test_update_contact_allowed_fields() -> None:
    route = respx.put(f"{BASE}/users/501").mock(
        return_value=httpx.Response(200, json={"user": _USER})
    )
    await get_tool("update_contact").fn(
        contact_id="501", cost_per_hour="25", service_request_approver="True",
        udf_fields='{"udf_char1": "x"}',
    )
    user = decode_body(route.calls[0])["user"]
    assert user == {
        "cost_per_hour": "25",
        "service_request_approver": True,
        "user_udf_fields": {"udf_char1": "x"},
    }


async def test_update_contact_nothing() -> None:
    result = await get_tool("update_contact").fn(contact_id="501")
    assert result["error"] == "Nothing to update"


async def test_update_contact_bad_udf_json() -> None:
    result = await get_tool("update_contact").fn(contact_id="501", udf_fields="{bad")
    assert "not valid JSON" in result["error"]
