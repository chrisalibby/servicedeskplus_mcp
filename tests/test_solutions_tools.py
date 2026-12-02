"""Tests for solutions / knowledge base tools."""

import httpx
import respx

from .conftest import BASE, decode_body, decode_get_params, get_tool

_TOPICS = {"topics": [{"id": "9", "name": "Hardware"}]}


@respx.mock
async def test_search_solutions_url() -> None:
    route = respx.get(f"{BASE}/solutions").mock(
        return_value=httpx.Response(200, json={"solutions": []})
    )
    result = await get_tool("search_solutions").fn(query="password")
    assert route.called
    assert result == {"solutions": []}


@respx.mock
async def test_get_solution_url() -> None:
    route = respx.get(f"{BASE}/solutions/1").mock(
        return_value=httpx.Response(200, json={"solution": {"id": "1"}})
    )
    await get_tool("get_solution").fn(solution_id="1")
    assert route.called


@respx.mock
async def test_create_solution_payload_shape() -> None:
    respx.get(f"{BASE}/topics").mock(return_value=httpx.Response(200, json=_TOPICS))
    route = respx.post(f"{BASE}/solutions").mock(
        return_value=httpx.Response(200, json={"solution": {"id": "1"}})
    )
    await get_tool("create_solution").fn(
        title="MCP TEST SOLUTION", description="<p>desc</p>", topic="Hardware", keywords="a,b"
    )
    payload = decode_body(route.calls[0])
    assert payload["solution"]["title"] == "MCP TEST SOLUTION"
    assert payload["solution"]["description"] == "<p>desc</p>"
    assert payload["solution"]["topic"] == {"id": "9"}
    assert payload["solution"]["keywords"] == "a,b"


@respx.mock
async def test_update_solution_payload_shape() -> None:
    route = respx.put(f"{BASE}/solutions/1").mock(
        return_value=httpx.Response(200, json={"solution": {"id": "1"}})
    )
    await get_tool("update_solution").fn(
        solution_id="1", title="Updated", approval_status="Approved"
    )
    payload = decode_body(route.calls[0])
    assert payload["solution"]["title"] == "Updated"
    assert payload["solution"]["approval_status"] == {"name": "Approved"}


@respx.mock
async def test_delete_solution_moves_to_trash_then_purges() -> None:
    trash_route = respx.delete(f"{BASE}/solutions/1/_move_to_trash").mock(
        return_value=httpx.Response(200, json={"response_status": {"status": "success"}})
    )
    purge_route = respx.delete(f"{BASE}/solutions/1").mock(
        return_value=httpx.Response(200, json={"response_status": {"status": "success"}})
    )
    await get_tool("delete_solution").fn(solution_id="1")
    assert trash_route.called
    assert purge_route.called


@respx.mock
async def test_delete_solution_stops_if_trash_fails() -> None:
    trash_route = respx.delete(f"{BASE}/solutions/1/_move_to_trash").mock(
        return_value=httpx.Response(400, json={"response_status": {"status": "failed"}})
    )
    purge_route = respx.delete(f"{BASE}/solutions/1").mock(
        return_value=httpx.Response(200, json={"response_status": {"status": "success"}})
    )
    result = await get_tool("delete_solution").fn(solution_id="1")
    assert trash_route.called
    assert not purge_route.called
    assert "error" in result


@respx.mock
async def test_add_solution_attachment_multipart(tmp_path) -> None:
    f = tmp_path / "note.txt"
    f.write_text("hello")
    route = respx.put(f"{BASE}/solutions/1/upload").mock(
        return_value=httpx.Response(200, json={"attachment": {"id": "9"}})
    )
    result = await get_tool("add_solution_attachment").fn(solution_id="1", file_path=str(f))
    assert route.called
    assert result == {"attachment": {"id": "9"}}


@respx.mock
async def test_list_solution_topics_url() -> None:
    route = respx.get(f"{BASE}/topics").mock(
        return_value=httpx.Response(200, json={"topics": []})
    )
    result = await get_tool("list_solution_topics").fn()
    assert route.called
    assert result == {"topics": []}


@respx.mock
async def test_create_solution_topic_payload_shape() -> None:
    route = respx.post(f"{BASE}/topics").mock(
        return_value=httpx.Response(200, json={"topic": {"id": "1"}})
    )
    await get_tool("create_solution_topic").fn(name="New Topic", parent="4")
    payload = decode_body(route.calls[0])
    assert payload["topic"] == {"name": "New Topic", "parent": {"id": "4"}}


@respx.mock
async def test_search_solutions_filters_and_paging() -> None:
    route = respx.get(f"{BASE}/solutions").mock(
        return_value=httpx.Response(200, json={"solutions": []})
    )
    await get_tool("search_solutions").fn(
        query="vpn", search_in="keywords", topic="Software", approval_status="Approved",
        public_only=True, page=2, page_size=10,
    )
    info = decode_get_params(route.calls[0])["list_info"]
    assert info["start_index"] == 11
    crit = info["search_criteria"]
    assert crit[0] == {"field": "keywords", "condition": "contains", "value": "vpn"}
    assert [c["field"] for c in crit[1:]] == ["topic.name", "approval_status.name", "is_public"]
    assert all(c["logical_operator"] == "AND" for c in crit[1:])


async def test_search_solutions_bad_field() -> None:
    result = await get_tool("search_solutions").fn(query="x", search_in="body")
    assert "search_in" in result["error"]


@respx.mock
async def test_create_solution_extra_fields_resolve_owner() -> None:
    owner = respx.get(f"{BASE}/solutions/owner").mock(
        return_value=httpx.Response(
            200, json={"owner": [{"id": "17", "email_id": "tech@example.com"}]}
        )
    )
    route = respx.post(f"{BASE}/solutions").mock(
        return_value=httpx.Response(200, json={"solution": {"id": "1"}})
    )
    await get_tool("create_solution").fn(
        title="t", description="d", topic="9", is_public="true", review_date="2027-06-01",
        expiry_date="2028-01-01", owners="tech@example.com",
    )
    crit = decode_get_params(owner.calls[0])["list_info"]["search_criteria"]
    assert crit[0]["field"] == "email_id"
    sol = decode_body(route.calls[0])["solution"]
    assert sol["topic"] == {"id": "9"}
    assert sol["is_public"] is True
    assert sol["owner"] == [{"id": "17"}]
    assert sol["review_date"]["value"].isdigit()
    assert sol["expiry_date"]["value"].isdigit()


async def test_update_solution_nothing() -> None:
    result = await get_tool("update_solution").fn(solution_id="1")
    assert result["error"] == "Nothing to update"


@respx.mock
async def test_list_solution_related_paths() -> None:
    route = respx.get(f"{BASE}/solutions/1/solution_relations").mock(
        return_value=httpx.Response(200, json={"solution_relations": []})
    )
    await get_tool("list_solution_related").fn(solution_id="1", relation="related_solutions")
    assert route.called
    bad = await get_tool("list_solution_related").fn(solution_id="1", relation="likes")
    assert "error" in bad


@respx.mock
async def test_solution_comment_crud() -> None:
    add = respx.post(f"{BASE}/solutions/1/comments").mock(
        return_value=httpx.Response(200, json={"comment": {"id": "5"}})
    )
    edit = respx.put(f"{BASE}/solutions/1/comments/5").mock(
        return_value=httpx.Response(200, json={"comment": {"id": "5"}})
    )
    delete = respx.delete(f"{BASE}/solutions/1/comments/5").mock(
        return_value=httpx.Response(200, json={})
    )
    await get_tool("add_solution_comment").fn(solution_id="1", content="hi", is_public=True)
    assert decode_body(add.calls[0]) == {"comment": {"content": "hi", "is_public": True}}
    await get_tool("update_solution_comment").fn(solution_id="1", comment_id="5", content="x")
    assert decode_body(edit.calls[0]) == {"comment": {"content": "x"}}
    await get_tool("delete_solution_comment").fn(solution_id="1", comment_id="5")
    assert delete.called


@respx.mock
async def test_update_solution_topic_resolves_parent_name() -> None:
    respx.get(f"{BASE}/topics").mock(return_value=httpx.Response(200, json=_TOPICS))
    route = respx.put(f"{BASE}/topics/3").mock(
        return_value=httpx.Response(200, json={"topic": {"id": "3"}})
    )
    await get_tool("update_solution_topic").fn(topic_id="3", name="New", parent="Hardware")
    assert decode_body(route.calls[0]) == {"topic": {"name": "New", "parent": {"id": "9"}}}


@respx.mock
async def test_get_and_delete_solution_topic() -> None:
    get = respx.get(f"{BASE}/topics/3").mock(
        return_value=httpx.Response(200, json={"topic": {"id": "3"}})
    )
    delete = respx.delete(f"{BASE}/topics/3").mock(return_value=httpx.Response(200, json={}))
    await get_tool("get_solution_topic").fn(topic_id="3")
    await get_tool("delete_solution_topic").fn(topic_id="3")
    assert get.called and delete.called
