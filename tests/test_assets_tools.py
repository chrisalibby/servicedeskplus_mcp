"""Comprehensive tests for asset and workstation tools."""

import httpx
import respx

from .conftest import BASE, decode_body, decode_get_params, get_tool

# ---------------------------------------------------------------------------
# list_assets
# ---------------------------------------------------------------------------

@respx.mock
async def test_list_assets_default_no_filters() -> None:
    route = respx.get(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"assets": []})
    )
    await get_tool("list_assets").fn()
    params = decode_get_params(route.calls[0])
    assert params["list_info"]["start_index"] == 1
    assert params["list_info"]["row_count"] == 25
    assert "search_criteria" not in params["list_info"]


@respx.mock
async def test_list_assets_type_filter() -> None:
    route = respx.get(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"assets": []})
    )
    await get_tool("list_assets").fn(asset_type="Laptop")
    params = decode_get_params(route.calls[0])
    criteria = params["list_info"]["search_criteria"]
    assert criteria[0] == {"field": "product_type.name", "condition": "is", "value": "Laptop"}


@respx.mock
async def test_list_assets_state_filter() -> None:
    route = respx.get(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"assets": []})
    )
    await get_tool("list_assets").fn(state="In Use")
    params = decode_get_params(route.calls[0])
    criteria = params["list_info"]["search_criteria"]
    assert criteria[0] == {"field": "state.name", "condition": "is", "value": "In Use"}


@respx.mock
async def test_list_assets_both_filters() -> None:
    route = respx.get(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"assets": []})
    )
    await get_tool("list_assets").fn(asset_type="Desktop", state="In Store")
    params = decode_get_params(route.calls[0])
    criteria = params["list_info"]["search_criteria"]
    assert len(criteria) == 2
    fields = {c["field"] for c in criteria}
    assert fields == {"product_type.name", "state.name"}
    assert criteria[1]["logical_operator"] == "AND"


@respx.mock
async def test_list_assets_serial_number_filter() -> None:
    route = respx.get(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"assets": []})
    )
    await get_tool("list_assets").fn(serial_number="SN12345")
    params = decode_get_params(route.calls[0])
    criteria = params["list_info"]["search_criteria"]
    # "serial_number" 400s "Invalid Input" as a filter (confirmed live)
    assert criteria[0] == {"field": "org_serial_number", "condition": "is", "value": "SN12345"}


@respx.mock
async def test_list_assets_missing_product_type_filter() -> None:
    route = respx.get(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"assets": []})
    )
    await get_tool("list_assets").fn(missing_product_type=True)
    params = decode_get_params(route.calls[0])
    criteria = params["list_info"]["search_criteria"]
    assert criteria[0] == {"field": "product_type", "condition": "is", "values": []}


@respx.mock
async def test_list_assets_sort_params() -> None:
    route = respx.get(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"assets": []})
    )
    await get_tool("list_assets").fn(sort_field="created_time", sort_order="desc")
    params = decode_get_params(route.calls[0])
    assert params["list_info"]["sort_field"] == "created_time"
    assert params["list_info"]["sort_order"] == "desc"


@respx.mock
async def test_list_assets_pagination() -> None:
    route = respx.get(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"assets": []})
    )
    await get_tool("list_assets").fn(page=3, page_size=50)
    params = decode_get_params(route.calls[0])
    assert params["list_info"]["start_index"] == 101
    assert params["list_info"]["row_count"] == 50


# ---------------------------------------------------------------------------
# get_asset
# ---------------------------------------------------------------------------

@respx.mock
async def test_get_asset_url() -> None:
    route = respx.get(f"{BASE}/assets/100").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "100"}})
    )
    result = await get_tool("get_asset").fn(asset_id="100")
    assert route.called
    assert result["asset"]["id"] == "100"


# ---------------------------------------------------------------------------
# create_asset
# ---------------------------------------------------------------------------

@respx.mock
async def test_create_asset_numeric_product_id_skips_lookup() -> None:
    route = respx.post(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "200"}})
    )
    await get_tool("create_asset").fn(name="LAPTOP-001", product="4586")
    payload = decode_body(route.calls[0])
    assert payload["asset"]["name"] == "LAPTOP-001"
    assert payload["asset"]["product"] == {"id": "4586"}
    assert "asset_type" not in payload["asset"]
    assert "product_type" not in payload["asset"]


@respx.mock
async def test_create_asset_resolves_product_name() -> None:
    respx.get(f"{BASE}/products").mock(
        return_value=httpx.Response(200, json={
            "products": [{"id": "4586", "name": "HP EliteBook 840 G8"}]
        })
    )
    route = respx.post(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "201"}})
    )
    await get_tool("create_asset").fn(name="LAPTOP-002", product="HP EliteBook 840 G8")
    payload = decode_body(route.calls[0])
    assert payload["asset"]["product"] == {"id": "4586"}


@respx.mock
async def test_create_asset_unresolvable_product_returns_error() -> None:
    respx.get(f"{BASE}/products").mock(
        return_value=httpx.Response(200, json={"products": []})
    )
    post_route = respx.post(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "202"}})
    )
    result = await get_tool("create_asset").fn(name="LAPTOP-003", product="Nonexistent")
    assert "error" in result
    assert "No match" in result["error"]
    assert not post_route.called


@respx.mock
async def test_create_asset_with_product_type_id() -> None:
    route = respx.post(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "203"}})
    )
    await get_tool("create_asset").fn(
        name="LAPTOP-004", product="4586", product_type="3361"
    )
    payload = decode_body(route.calls[0])
    assert payload["asset"]["product"] == {"id": "4586"}
    assert payload["asset"]["product_type"] == {"id": "3361"}


@respx.mock
async def test_create_asset_all_optional_fields() -> None:
    route = respx.post(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "204"}})
    )
    await get_tool("create_asset").fn(
        name="DESKTOP-010",
        product="4590",
        serial_number="SN12345",
        vendor="Dell",
        site="HQ",
        department="IT",
        assigned_to="jdoe",
    )
    payload = decode_body(route.calls[0])
    asset = payload["asset"]
    assert asset["org_serial_number"] == "SN12345"
    assert asset["vendor"] == {"name": "Dell"}
    assert asset["site"] == {"name": "HQ"}
    assert asset["department"] == {"name": "IT"}
    assert asset["user"] == {"name": "jdoe"}


@respx.mock
async def test_create_asset_depreciation_with_numeric_type() -> None:
    route = respx.post(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "205"}})
    )
    await get_tool("create_asset").fn(
        name="LAPTOP-005",
        product="4586",
        depreciation_type="1",
        useful_life="36",
        salvage_value="150.00",
    )
    payload = decode_body(route.calls[0])
    assert payload["asset"]["asset_depreciation"] == {
        "depreciation_type": {"id": "1"},
        "useful_life": "36",
        "salvage_value": "150.00",
    }


@respx.mock
async def test_create_asset_depreciation_resolves_type_name() -> None:
    respx.get(f"{BASE}/depreciation_types").mock(
        return_value=httpx.Response(200, json={
            "depreciation_types": [{"id": "1", "name": "Straight Line"}]
        })
    )
    route = respx.post(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "206"}})
    )
    await get_tool("create_asset").fn(
        name="LAPTOP-006", product="4586", depreciation_type="Straight Line"
    )
    payload = decode_body(route.calls[0])
    assert payload["asset"]["asset_depreciation"] == {"depreciation_type": {"id": "1"}}


@respx.mock
async def test_create_asset_no_depreciation_fields_omits_key() -> None:
    route = respx.post(f"{BASE}/assets").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "207"}})
    )
    await get_tool("create_asset").fn(name="LAPTOP-007", product="4586")
    payload = decode_body(route.calls[0])
    assert "asset_depreciation" not in payload["asset"]


# ---------------------------------------------------------------------------
# update_asset
# ---------------------------------------------------------------------------

@respx.mock
async def test_update_asset_state_key_name() -> None:
    route = respx.put(f"{BASE}/assets/100").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "100"}})
    )
    await get_tool("update_asset").fn(
        asset_id="100", state="In Repair", state_comment="sent for repair"
    )
    payload = decode_body(route.calls[0])
    # "asset_state" is rejected with "Extra key found in JSON" (confirmed live)
    assert payload["asset"]["state"] == {"name": "In Repair"}
    assert payload["asset"]["state_history_comments"] == "sent for repair"
    assert "asset_state" not in payload["asset"]


@respx.mock
async def test_update_asset_assigned_to_uses_user() -> None:
    route = respx.put(f"{BASE}/assets/100").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "100"}})
    )
    await get_tool("update_asset").fn(asset_id="100", assigned_to="jdoe@example.com")
    payload = decode_body(route.calls[0])
    # "used_by" is rejected with "Extra key found in JSON" (confirmed live)
    assert payload["asset"]["user"] == {"email_id": "jdoe@example.com"}
    assert "used_by" not in payload["asset"]


@respx.mock
async def test_update_asset_all_empty_returns_error() -> None:
    route = respx.put(f"{BASE}/assets/100").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "100"}})
    )
    result = await get_tool("update_asset").fn(asset_id="100")
    assert "Nothing to update" in result["error"]
    assert not route.called


@respx.mock
async def test_update_asset_site_and_department() -> None:
    route = respx.put(f"{BASE}/assets/100").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "100"}})
    )
    await get_tool("update_asset").fn(
        asset_id="100", site="Branch Office", department="Finance"
    )
    payload = decode_body(route.calls[0])
    assert payload["asset"]["site"] == {"name": "Branch Office"}
    assert payload["asset"]["department"] == {"name": "Finance"}


@respx.mock
async def test_update_asset_depreciation_fields() -> None:
    route = respx.put(f"{BASE}/assets/100").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "100"}})
    )
    await get_tool("update_asset").fn(
        asset_id="100",
        depreciation_type="2",
        useful_life="48",
        salvage_value="200.00",
    )
    payload = decode_body(route.calls[0])
    assert payload["asset"]["asset_depreciation"] == {
        "depreciation_type": {"id": "2"},
        "useful_life": "48",
        "salvage_value": "200.00",
    }


# ---------------------------------------------------------------------------
# list_depreciation_types
# ---------------------------------------------------------------------------

@respx.mock
async def test_list_depreciation_types() -> None:
    route = respx.get(f"{BASE}/depreciation_types").mock(
        return_value=httpx.Response(200, json={"depreciation_types": []})
    )
    await get_tool("list_depreciation_types").fn()
    assert route.called


# ---------------------------------------------------------------------------
# list_workstations / get_workstation
# ---------------------------------------------------------------------------

@respx.mock
async def test_list_workstations_default() -> None:
    route = respx.get(f"{BASE}/workstations").mock(
        return_value=httpx.Response(200, json={"workstations": []})
    )
    await get_tool("list_workstations").fn()
    params = decode_get_params(route.calls[0])
    assert params["list_info"]["start_index"] == 1
    assert params["list_info"]["row_count"] == 25


@respx.mock
async def test_list_workstations_page2() -> None:
    route = respx.get(f"{BASE}/workstations").mock(
        return_value=httpx.Response(200, json={"workstations": []})
    )
    await get_tool("list_workstations").fn(page=2)
    params = decode_get_params(route.calls[0])
    assert params["list_info"]["start_index"] == 26


@respx.mock
async def test_get_workstation_url() -> None:
    route = respx.get(f"{BASE}/workstations/55").mock(
        return_value=httpx.Response(200, json={"workstation": {"id": "55"}})
    )
    result = await get_tool("get_workstation").fn(workstation_id="55")
    assert route.called
    assert result["workstation"]["id"] == "55"


# ---------------------------------------------------------------------------
# error handling — errors return readable dicts, not exceptions
# ---------------------------------------------------------------------------

@respx.mock
async def test_404_returns_error_dict() -> None:
    respx.get(f"{BASE}/assets/999").mock(
        return_value=httpx.Response(404, json={
            "response_status": {"messages": [{"message": "Asset not found"}], "status": "failed"}
        })
    )
    result = await get_tool("get_asset").fn(asset_id="999")
    assert "error" in result
    assert result["status_code"] == 404


@respx.mock
async def test_500_returns_error_dict() -> None:
    respx.post(f"{BASE}/assets").mock(
        return_value=httpx.Response(500, json={
            "response_status": {"messages": [{"message": "Internal error"}], "status": "failed"}
        })
    )
    result = await get_tool("create_asset").fn(name="X", product="4586")
    assert "error" in result
    assert result["status_code"] == 500


@respx.mock
async def test_403_returns_error_dict() -> None:
    respx.get(f"{BASE}/assets").mock(
        return_value=httpx.Response(403, json={
            "response_status": {"messages": [{"message": "Forbidden"}], "status": "failed"}
        })
    )
    result = await get_tool("list_assets").fn()
    assert "error" in result
    assert result["status_code"] == 403


# ---------------------------------------------------------------------------
# delete_asset
# ---------------------------------------------------------------------------

@respx.mock
async def test_delete_asset_url() -> None:
    route = respx.delete(f"{BASE}/assets/100").mock(
        return_value=httpx.Response(200, json={"response_status": {"status": "success"}})
    )
    await get_tool("delete_asset").fn(asset_id="100")
    assert route.called


# ---------------------------------------------------------------------------
# type-scoped sub-resources
# ---------------------------------------------------------------------------

def _mock_asset_type(asset_id: str = "100", plural: str = "asset_laptops") -> respx.Route:
    return respx.get(f"{BASE}/assets/{asset_id}").mock(
        return_value=httpx.Response(200, json={
            "asset": {"id": asset_id, "is_loaned": False,
                      "product_type": {"api_plural_name": plural}}
        })
    )


@respx.mock
async def test_get_asset_full_details_uses_type_path() -> None:
    _mock_asset_type()
    route = respx.get(f"{BASE}/asset_laptops/100").mock(
        return_value=httpx.Response(200, json={"asset_laptop": {"id": "100"}})
    )
    result = await get_tool("get_asset").fn(asset_id="100", full_details=True)
    assert route.called
    assert result["asset_laptop"]["id"] == "100"


@respx.mock
async def test_get_asset_history_uses_type_path() -> None:
    _mock_asset_type()
    route = respx.get(f"{BASE}/asset_laptops/100/_history").mock(
        return_value=httpx.Response(200, json={"history": []})
    )
    await get_tool("get_asset_history").fn(asset_id="100", page=2, page_size=10)
    params = decode_get_params(route.calls[0])
    assert params["list_info"]["start_index"] == 11


@respx.mock
async def test_typed_path_without_product_type_errors() -> None:
    respx.get(f"{BASE}/assets/100").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "100"}})
    )
    result = await get_tool("get_asset_history").fn(asset_id="100")
    assert "no product type" in result["error"]


@respx.mock
async def test_list_asset_related() -> None:
    _mock_asset_type()
    route = respx.get(f"{BASE}/asset_laptops/100/softwares").mock(
        return_value=httpx.Response(200, json={"softwares": []})
    )
    await get_tool("list_asset_related").fn(asset_id="100", relation="softwares")
    assert route.called


async def test_list_asset_related_rejects_unknown_relation() -> None:
    result = await get_tool("list_asset_related").fn(asset_id="100", relation="bogus")
    assert "Unknown relation" in result["error"]


@respx.mock
async def test_add_asset_cost_payload() -> None:
    _mock_asset_type()
    route = respx.post(f"{BASE}/asset_laptops/100/costs").mock(
        return_value=httpx.Response(200, json={"asset_sub_cost": {"id": "7"}})
    )
    await get_tool("add_asset_cost").fn(
        asset_id="100", amount="12.50", cost_factor="Service Cost",
        date="1796062407123", description="fan replaced",
    )
    cost = decode_body(route.calls[0])["asset_sub_cost"]
    assert cost == {
        "amount": 12.5,
        "cost_factor": {"name": "Service Cost"},
        "date": {"value": "1796062407123"},
        "description": "fan replaced",
    }


@respx.mock
async def test_update_and_delete_asset_cost() -> None:
    _mock_asset_type()
    put = respx.put(f"{BASE}/asset_laptops/100/costs/7").mock(
        return_value=httpx.Response(200, json={"asset_sub_cost": {"id": "7"}})
    )
    delete = respx.delete(f"{BASE}/asset_laptops/100/costs/7").mock(
        return_value=httpx.Response(200, json={"response_status": {"status": "success"}})
    )
    await get_tool("update_asset_cost").fn(asset_id="100", cost_id="7", amount="20")
    assert decode_body(put.calls[0])["asset_sub_cost"] == {"amount": 20.0}
    await get_tool("delete_asset_cost").fn(asset_id="100", cost_id="7")
    assert delete.called


@respx.mock
async def test_link_and_unlink_asset_connection() -> None:
    _mock_asset_type()
    post = respx.post(f"{BASE}/asset_laptops/100/asset_connections").mock(
        return_value=httpx.Response(200, json={"asset_connection": {}})
    )
    delete = respx.delete(f"{BASE}/asset_laptops/100/asset_connections").mock(
        return_value=httpx.Response(200, json={"response_status": {"status": "success"}})
    )
    await get_tool("link_asset").fn(asset_id="100", other_asset_id="200")
    await get_tool("unlink_asset").fn(asset_id="100", other_asset_id="200")
    expected = {"asset_connection": {"child_asset": {"id": "200"}}}
    assert decode_body(post.calls[0]) == expected
    assert decode_body(delete.calls[0]) == expected


@respx.mock
async def test_link_asset_component_path() -> None:
    _mock_asset_type()
    post = respx.post(f"{BASE}/asset_laptops/100/component_attachments").mock(
        return_value=httpx.Response(200, json={"component_attachment": {}})
    )
    await get_tool("link_asset").fn(asset_id="100", other_asset_id="300", relation="component")
    assert decode_body(post.calls[0]) == {"component_attachment": {"child_asset": {"id": "300"}}}


@respx.mock
async def test_business_service_link_and_unlink() -> None:
    _mock_asset_type()
    post = respx.post(f"{BASE}/asset_laptops/100/business_service_connections").mock(
        return_value=httpx.Response(200, json={})
    )
    delete = respx.delete(f"{BASE}/asset_laptops/100/business_service_connections").mock(
        return_value=httpx.Response(200, json={})
    )
    await get_tool("link_asset_business_service").fn(asset_id="100", service="Email")
    await get_tool("unlink_asset_business_service").fn(asset_id="100", service="4")
    assert decode_body(post.calls[0]) == {
        "business_service_connection": {"service_category": {"name": "Email"}}
    }
    assert decode_body(delete.calls[0]) == {
        "business_service_connection": {"service_category": {"id": "4"}}
    }


# ---------------------------------------------------------------------------
# set_request_assets
# ---------------------------------------------------------------------------

@respx.mock
async def test_set_request_assets_add_merges() -> None:
    respx.get(f"{BASE}/requests/50").mock(
        return_value=httpx.Response(200, json={"request": {"assets": [{"id": "1"}]}})
    )
    put = respx.put(f"{BASE}/requests/50").mock(
        return_value=httpx.Response(200, json={"request": {"assets": [
            {"id": "1", "name": "a"}, {"id": "2", "name": "b"}]}})
    )
    result = await get_tool("set_request_assets").fn(request_id="RE-50", asset_ids=["2", "1"])
    assert decode_body(put.calls[0]) == {"request": {"assets": [{"id": "1"}, {"id": "2"}]}}
    assert [a["id"] for a in result["assets"]] == ["1", "2"]


@respx.mock
async def test_set_request_assets_remove() -> None:
    respx.get(f"{BASE}/requests/50").mock(
        return_value=httpx.Response(200, json={"request": {"assets": [{"id": "1"}, {"id": "2"}]}})
    )
    put = respx.put(f"{BASE}/requests/50").mock(
        return_value=httpx.Response(200, json={"request": {"assets": []}})
    )
    await get_tool("set_request_assets").fn(request_id="50", asset_ids=["1"], mode="remove")
    assert decode_body(put.calls[0]) == {"request": {"assets": [{"id": "2"}]}}


@respx.mock
async def test_set_request_assets_replace_skips_get() -> None:
    get = respx.get(f"{BASE}/requests/50")
    put = respx.put(f"{BASE}/requests/50").mock(
        return_value=httpx.Response(200, json={"request": {"assets": []}})
    )
    await get_tool("set_request_assets").fn(request_id="50", asset_ids=[], mode="replace")
    assert not get.called
    assert decode_body(put.calls[0]) == {"request": {"assets": []}}


# ---------------------------------------------------------------------------
# loans
# ---------------------------------------------------------------------------

@respx.mock
async def test_create_asset_loan_payload() -> None:
    route = respx.post(f"{BASE}/asset_loans").mock(
        return_value=httpx.Response(200, json={"asset_loan": {"id": "18"}})
    )
    await get_tool("create_asset_loan").fn(
        asset_ids=["4680306"], loaned_to="user@example.com",
        start="1796062478612", end="1796148878612", site="Main Branch", comments="loaner",
    )
    loan = decode_body(route.calls[0])["asset_loan"]
    assert loan["loaned_to"] == {"email_id": "user@example.com"}
    assert loan["end_time"] == loan["extended_to"] == {"value": "1796148878612"}
    assert loan["loaned_assets"] == [{
        "asset": {"id": "4680306"},
        "start_time": {"value": "1796062478612"},
        "end_time": {"value": "1796148878612"},
    }]
    assert loan["site"] == {"name": "Main Branch"}
    assert "assets" not in loan


@respx.mock
async def test_extend_asset_loan() -> None:
    route = respx.put(f"{BASE}/asset_loans/18").mock(
        return_value=httpx.Response(200, json={"asset_loan": {"id": "18"}})
    )
    await get_tool("extend_asset_loan").fn(loan_id="18", extended_to="1796321678612")
    assert decode_body(route.calls[0]) == {
        "asset_loan": {"extended_to": {"value": "1796321678612"}}
    }


@respx.mock
async def test_list_asset_loans_filters() -> None:
    route = respx.get(f"{BASE}/asset_loans").mock(
        return_value=httpx.Response(200, json={"asset_loans": []})
    )
    await get_tool("list_asset_loans").fn(status="On Loan", loaned_to="user@example.com")
    criteria = decode_get_params(route.calls[0])["list_info"]["search_criteria"]
    assert criteria[0] == {"field": "status", "condition": "is", "value": "On Loan"}
    assert criteria[1]["field"] == "loaned_to.email_id"


@respx.mock
async def test_return_loaned_asset_changes_state() -> None:
    respx.get(f"{BASE}/assets/5").mock(side_effect=[
        httpx.Response(200, json={"asset": {"id": "5", "is_loaned": True}}),
        httpx.Response(200, json={"asset": {"id": "5", "is_loaned": False,
                                            "state": {"name": "In Store"}}}),
    ])
    put = respx.put(f"{BASE}/assets/5").mock(
        return_value=httpx.Response(200, json={"asset": {"id": "5"}})
    )
    result = await get_tool("return_loaned_asset").fn(asset_id="5", comment="back")
    assert decode_body(put.calls[0]) == {
        "asset": {"state": {"name": "In Store"}, "state_history_comments": "back"}
    }
    assert result == {"asset_id": "5", "returned": True, "state": "In Store"}


@respx.mock
async def test_return_loaned_asset_refuses_when_not_loaned() -> None:
    _mock_asset_type("5")
    put = respx.put(f"{BASE}/assets/5")
    result = await get_tool("return_loaned_asset").fn(asset_id="5")
    assert "not on loan" in result["error"]
    assert not put.called


# ---------------------------------------------------------------------------
# software, vendors, products
# ---------------------------------------------------------------------------

@respx.mock
async def test_list_software_filters() -> None:
    route = respx.get(f"{BASE}/softwares").mock(
        return_value=httpx.Response(200, json={"softwares": []})
    )
    await get_tool("list_software").fn(search="Chrome", software_type="Prohibited")
    criteria = decode_get_params(route.calls[0])["list_info"]["search_criteria"]
    assert criteria[0] == {"field": "name", "condition": "contains", "value": "Chrome"}
    assert criteria[1] == {"logical_operator": "AND", "field": "type.name",
                           "condition": "is", "value": "Prohibited"}


@respx.mock
async def test_create_and_update_software() -> None:
    post = respx.post(f"{BASE}/softwares").mock(
        return_value=httpx.Response(200, json={"software": {"id": "9"}})
    )
    put = respx.put(f"{BASE}/softwares/9").mock(
        return_value=httpx.Response(200, json={"software": {"id": "9"}})
    )
    await get_tool("create_software").fn(name="Tool", manufacturer="1")
    assert decode_body(post.calls[0])["software"] == {
        "name": "Tool", "manufacturer": {"id": "1"},
        "type": {"name": "Managed"}, "category": {"name": "Others"},
    }
    await get_tool("update_software").fn(software_id="9", software_type="Prohibited")
    assert decode_body(put.calls[0]) == {"software": {"type": {"name": "Prohibited"}}}


@respx.mock
async def test_list_software_installations_by_software() -> None:
    route = respx.get(f"{BASE}/software_installations").mock(
        return_value=httpx.Response(200, json={"software_installations": []})
    )
    await get_tool("list_software_installations").fn(software_id="158707")
    criteria = decode_get_params(route.calls[0])["list_info"]["search_criteria"]
    assert criteria == [{"field": "software.id", "condition": "is", "value": "158707"}]


async def test_list_software_lookups_unknown_kind() -> None:
    result = await get_tool("list_software_lookups").fn(kind="bogus")
    assert "Unknown kind" in result["error"]


@respx.mock
async def test_vendor_crud() -> None:
    post = respx.post(f"{BASE}/vendors").mock(
        return_value=httpx.Response(200, json={"vendor": {"id": "3"}})
    )
    put = respx.put(f"{BASE}/vendors/3").mock(
        return_value=httpx.Response(200, json={"vendor": {"id": "3"}})
    )
    delete = respx.delete(f"{BASE}/vendors/3").mock(
        return_value=httpx.Response(200, json={})
    )
    await get_tool("create_vendor").fn(name="Acme", phone="555")
    assert decode_body(post.calls[0])["vendor"] == {
        "name": "Acme", "phone": "555", "currency": {"name": "US Dollar"}
    }
    await get_tool("update_vendor").fn(vendor_id="3", contact_person="Pat")
    assert decode_body(put.calls[0]) == {"vendor": {"contact_person": "Pat"}}
    await get_tool("delete_vendor").fn(vendor_id="3")
    assert delete.called


@respx.mock
async def test_create_product_resolves_type() -> None:
    respx.get(f"{BASE}/product_types").mock(
        return_value=httpx.Response(200, json={"product_types": [{"id": "3361", "name": "Laptop"}]})
    )
    post = respx.post(f"{BASE}/products").mock(
        return_value=httpx.Response(200, json={"product": {"id": "1"}})
    )
    await get_tool("create_product").fn(name="Latitude", product_type="Laptop", cost="999")
    assert decode_body(post.calls[0])["product"] == {
        "name": "Latitude", "cost": 999.0, "all_product_type": {"id": "3361"}
    }
