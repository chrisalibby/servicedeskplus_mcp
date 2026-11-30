"""Asset tools for ServiceDesk Plus: assets and their sub-resources, loans, software,
vendors, products and workstations."""

import json
import time
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP

from ..client import SDPClient, get_client
from ._util import and_criteria, date_to_epoch_ms, normalize_id, resolve_ref

# relation name -> (sub-resource path, POST/DELETE body key)
_LINKS = {
    "connection": ("asset_connections", "asset_connection"),
    "attachment": ("asset_attachments", "asset_attachment"),
    "component": ("component_attachments", "component_attachment"),
}

_RELATED = (
    "costs",
    "contracts",
    "depreciation_values",
    "softwares",
    "service_packs",
    "network_adapters",
    "asset_attachments",
    "component_attachments",
    "child_assets",
    "asset_connections",
    "business_service_connections",
)

_SOFTWARE_LOOKUPS = {
    "types": "/software_types",
    "categories": "/software_categories",
    "license_types": "/software_license_types",
}

UserRef = Annotated[str, "User email, display name or numeric ID"]


def _ref(value: str) -> dict[str, str]:
    return {"id": value} if value.isdigit() else {"name": value}


def _user_ref(value: str) -> dict[str, str]:
    if "@" in value:
        return {"email_id": value}
    return _ref(value)


def _date(value: str, end_of_day: bool = False) -> dict[str, str]:
    return {"value": date_to_epoch_ms(value, end_of_day)}


def _list_params(
    page: int,
    page_size: int,
    filters: list[dict[str, Any]] | None = None,
    sort_field: str = "",
    sort_order: str = "",
) -> dict[str, str]:
    list_info: dict[str, Any] = {
        "start_index": (page - 1) * page_size + 1,
        "row_count": page_size,
        "get_total_count": True,
    }
    if sort_field:
        list_info["sort_field"] = sort_field
    if sort_order:
        list_info["sort_order"] = sort_order
    if filters:
        list_info["search_criteria"] = and_criteria(filters)
    return {"input_data": json.dumps({"list_info": list_info})}


async def _typed_path(c: SDPClient, asset_id: str) -> str | dict[str, Any]:
    # Per-asset sub-resources (costs, history, software, links) only exist on the
    # product-type path, e.g. /asset_laptops/{id}; /assets/{id}/... returns 400.
    aid = normalize_id(asset_id)
    r = await c.get(f"/assets/{aid}")
    if "error" in r:
        return r
    plural = ((r.get("asset") or {}).get("product_type") or {}).get("api_plural_name")
    if not plural:
        return {"error": f"Asset {aid} has no product type, so its sub-resources can't be reached"}
    return f"/{plural}/{aid}"


async def _asset_body(
    c: SDPClient,
    *,
    name: str = "",
    product: str = "",
    product_type: str = "",
    asset_tag: str = "",
    serial_number: str = "",
    barcode: str = "",
    state: str = "",
    state_comment: str = "",
    user: str = "",
    department: str = "",
    site: str = "",
    location: str = "",
    vendor: str = "",
    description: str = "",
    purchase_cost: str = "",
    acquisition_date: str = "",
    warranty_expiry: str = "",
    expiry_date: str = "",
    loanable: bool | None = None,
    retain_user_site: bool | None = None,
    depreciation_type: str = "",
    useful_life: str = "",
    salvage_value: str = "",
    udf_fields: str = "",
) -> dict[str, Any]:
    asset: dict[str, Any] = {}
    for key, value in (
        ("name", name),
        ("asset_tag", asset_tag),
        ("org_serial_number", serial_number),
        ("barcode", barcode),
        ("location", location),
        ("description", description),
        ("state_history_comments", state_comment),
    ):
        if value:
            asset[key] = value
    if state:
        asset["state"] = _ref(state)
    if user:
        asset["user"] = _user_ref(user)
    if department:
        asset["department"] = _ref(department)
    if site:
        asset["site"] = _ref(site)
    if vendor:
        asset["vendor"] = _ref(vendor)
    if purchase_cost:
        asset["purchase_cost"] = float(purchase_cost)
    if acquisition_date:
        asset["acquisition_date"] = _date(acquisition_date)
    if warranty_expiry:
        asset["warranty_expiry"] = _date(warranty_expiry, end_of_day=True)
    if expiry_date:
        asset["expiry_date"] = _date(expiry_date, end_of_day=True)
    if loanable is not None:
        asset["is_loanable"] = loanable
    if retain_user_site is not None:
        asset["retain_user_site"] = retain_user_site
    if udf_fields:
        try:
            asset["udf_fields"] = json.loads(udf_fields)
        except json.JSONDecodeError as e:
            return {"error": f"udf_fields must be a JSON object: {e}"}
    if product:
        ref = await resolve_ref(c, "/products", "products", product)
        if "error" in ref:
            return ref
        asset["product"] = ref
    if product_type:
        ref = await resolve_ref(c, "/product_types", "product_types", product_type)
        if "error" in ref:
            return ref
        asset["product_type"] = ref
    if depreciation_type or useful_life or salvage_value:
        depreciation: dict[str, Any] = {}
        if depreciation_type:
            ref = await resolve_ref(
                c, "/depreciation_types", "depreciation_types", depreciation_type
            )
            if "error" in ref:
                return ref
            depreciation["depreciation_type"] = ref
        if useful_life:
            depreciation["useful_life"] = useful_life
        if salvage_value:
            depreciation["salvage_value"] = salvage_value
        asset["asset_depreciation"] = depreciation
    return {"asset": asset}


_DEPRECIATION_HELP = (
    "Depreciation method name or numeric ID: 'Straight Line'=1, 'Declining Balance'=2, "
    "'Sum Of The Years Digit'=3, 'Double Declining Balance'=4. Use list_depreciation_types "
    "to confirm ids on this instance."
)


def register(app: FastMCP) -> None:
    # ------------------------------------------------------------------ assets

    @app.tool()
    async def list_assets(
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
        asset_type: Annotated[str, "Filter by product type name, e.g. 'Laptop'"] = "",
        state: Annotated[str, "Filter by state, e.g. 'In Use', 'In Store', 'In Repair'"] = "",
        search: Annotated[str, "Asset name contains this text"] = "",
        user: Annotated[str, "Assigned user's email address or display name"] = "",
        site: Annotated[str, "Site name"] = "",
        product: Annotated[str, "Product name"] = "",
        asset_tag: Annotated[str, "Exact asset tag"] = "",
        barcode: Annotated[str, "Exact barcode"] = "",
        serial_number: Annotated[str, "Filter by exact serial number, e.g. 'CNU1234ABC'"] = "",
        missing_product_type: Annotated[
            bool, "Return only assets with no product type set"
        ] = False,
        sort_field: Annotated[str, "Field to sort by, e.g. 'name' or 'created_time'"] = "",
        sort_order: Annotated[str, "Sort order: 'asc' or 'desc'"] = "",
    ) -> dict[str, Any]:
        """List assets with optional filtering."""
        filters: list[dict[str, Any]] = []
        if asset_type:
            filters.append({"field": "product_type.name", "condition": "is", "value": asset_type})
        if state:
            filters.append({"field": "state.name", "condition": "is", "value": state})
        if search:
            filters.append({"field": "name", "condition": "contains", "value": search})
        if user:
            field = "user.email_id" if "@" in user else "user.name"
            filters.append({"field": field, "condition": "is", "value": user})
        if site:
            filters.append({"field": "site.name", "condition": "is", "value": site})
        if product:
            filters.append({"field": "product.name", "condition": "is", "value": product})
        if asset_tag:
            filters.append({"field": "asset_tag", "condition": "is", "value": asset_tag})
        if barcode:
            filters.append({"field": "barcode", "condition": "is", "value": barcode})
        if missing_product_type:
            filters.append({"field": "product_type", "condition": "is", "values": []})
        if serial_number:
            filters.append(
                {"field": "org_serial_number", "condition": "is", "value": serial_number}
            )
        params = _list_params(page, page_size, filters, sort_field, sort_order)
        async with get_client() as c:
            return await c.get("/assets", params=params)

    @app.tool()
    async def get_asset(
        asset_id: Annotated[str, "Asset ID"],
        full_details: Annotated[
            bool,
            "Also fetch the type-specific record (hardware, OS, network, scan details for "
            "computers; extra fields for other types)",
        ] = False,
    ) -> dict[str, Any]:
        """Get a single asset by ID."""
        async with get_client() as c:
            r = await c.get(f"/assets/{normalize_id(asset_id)}")
            if not full_details or "error" in r:
                return r
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            return await c.get(path)

    @app.tool()
    async def create_asset(
        name: Annotated[str, "Asset name or tag"],
        product: Annotated[
            str,
            "Product name or numeric ID (e.g. 'HP EliteBook 840 G8'). "
            "Use list_products to browse.",
        ],
        product_type: Annotated[
            str,
            "Product type name or numeric ID (e.g. 'Laptop'). Usually inferred from the "
            "product; use list_product_types to browse.",
        ] = "",
        asset_tag: Annotated[str, "Asset tag"] = "",
        serial_number: Annotated[str, "Serial number"] = "",
        barcode: Annotated[str, "Barcode"] = "",
        state: Annotated[str, "State name, e.g. 'In Store' (default) or 'In Use'"] = "",
        assigned_to: Annotated[str, "User the asset is assigned to: email, name or ID"] = "",
        department: Annotated[str, "Department name"] = "",
        site: Annotated[str, "Site name"] = "",
        location: Annotated[str, "Free-text location, e.g. 'Server room rack 2'"] = "",
        vendor: Annotated[str, "Vendor name or ID"] = "",
        description: Annotated[str, "Description"] = "",
        purchase_cost: Annotated[str, "Purchase cost, e.g. '1299.99'"] = "",
        acquisition_date: Annotated[str, "Acquisition date, YYYY-MM-DD"] = "",
        warranty_expiry: Annotated[str, "Warranty expiry date, YYYY-MM-DD"] = "",
        expiry_date: Annotated[str, "Lease/asset expiry date, YYYY-MM-DD"] = "",
        loanable: Annotated[bool | None, "Whether the asset can be loaned"] = None,
        depreciation_type: Annotated[str, _DEPRECIATION_HELP] = "",
        useful_life: Annotated[str, "Useful life in months, e.g. '36'"] = "",
        salvage_value: Annotated[str, "Salvage value at end of useful life, e.g. '100.00'"] = "",
        udf_fields: Annotated[
            str, 'Custom fields as a JSON object, e.g. \'{"udf_char1": "value"}\''
        ] = "",
    ) -> dict[str, Any]:
        """Create a new asset record. The SDP license may cap the number of IT assets."""
        async with get_client() as c:
            body = await _asset_body(
                c,
                name=name,
                product=product,
                product_type=product_type,
                asset_tag=asset_tag,
                serial_number=serial_number,
                barcode=barcode,
                state=state,
                user=assigned_to,
                department=department,
                site=site,
                location=location,
                vendor=vendor,
                description=description,
                purchase_cost=purchase_cost,
                acquisition_date=acquisition_date,
                warranty_expiry=warranty_expiry,
                expiry_date=expiry_date,
                loanable=loanable,
                depreciation_type=depreciation_type,
                useful_life=useful_life,
                salvage_value=salvage_value,
                udf_fields=udf_fields,
            )
            if "error" in body:
                return body
            return await c.post("/assets", body)

    @app.tool()
    async def update_asset(
        asset_id: Annotated[str, "Asset ID"],
        name: Annotated[str, "Updated name"] = "",
        product: Annotated[str, "New product name or ID"] = "",
        state: Annotated[
            str, "New state, e.g. 'In Use', 'In Store', 'In Repair', 'Expired', 'Disposed'"
        ] = "",
        state_comment: Annotated[str, "Comment recorded in the asset's state history"] = "",
        assigned_to: Annotated[str, "User to assign the asset to: email, name or ID"] = "",
        department: Annotated[str, "New department name"] = "",
        site: Annotated[str, "New site name"] = "",
        location: Annotated[str, "Free-text location"] = "",
        asset_tag: Annotated[str, "Asset tag"] = "",
        serial_number: Annotated[str, "Serial number"] = "",
        barcode: Annotated[str, "Barcode"] = "",
        vendor: Annotated[str, "Vendor name or ID"] = "",
        description: Annotated[str, "Description"] = "",
        purchase_cost: Annotated[str, "Purchase cost"] = "",
        acquisition_date: Annotated[str, "Acquisition date, YYYY-MM-DD"] = "",
        warranty_expiry: Annotated[str, "Warranty expiry date, YYYY-MM-DD"] = "",
        expiry_date: Annotated[str, "Lease/asset expiry date, YYYY-MM-DD"] = "",
        loanable: Annotated[bool | None, "Whether the asset can be loaned"] = None,
        retain_user_site: Annotated[
            bool | None,
            "Keep the asset on its assigned user's site. Must be false to loan the asset.",
        ] = None,
        depreciation_type: Annotated[str, _DEPRECIATION_HELP] = "",
        useful_life: Annotated[str, "Useful life in months, e.g. '36'"] = "",
        salvage_value: Annotated[str, "Salvage value at end of useful life, e.g. '100.00'"] = "",
        udf_fields: Annotated[str, "Custom fields as a JSON object"] = "",
    ) -> dict[str, Any]:
        """Update an existing asset record. Moving a loaned asset out of 'In Use' returns it."""
        async with get_client() as c:
            body = await _asset_body(
                c,
                name=name,
                product=product,
                asset_tag=asset_tag,
                serial_number=serial_number,
                barcode=barcode,
                state=state,
                state_comment=state_comment,
                user=assigned_to,
                department=department,
                site=site,
                location=location,
                vendor=vendor,
                description=description,
                purchase_cost=purchase_cost,
                acquisition_date=acquisition_date,
                warranty_expiry=warranty_expiry,
                expiry_date=expiry_date,
                loanable=loanable,
                retain_user_site=retain_user_site,
                depreciation_type=depreciation_type,
                useful_life=useful_life,
                salvage_value=salvage_value,
                udf_fields=udf_fields,
            )
            if "error" in body:
                return body
            if not body["asset"]:
                return {"error": "Nothing to update: pass at least one field"}
            return await c.put(f"/assets/{normalize_id(asset_id)}", body)

    @app.tool()
    async def delete_asset(
        asset_id: Annotated[str, "Asset ID to delete"],
    ) -> dict[str, Any]:
        """Permanently delete an asset record. Unlike delete_request, this is NOT recoverable."""
        async with get_client() as c:
            return await c.delete(f"/assets/{normalize_id(asset_id)}")

    @app.tool()
    async def get_asset_history(
        asset_id: Annotated[str, "Asset ID"],
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
    ) -> dict[str, Any]:
        """Get an asset's history: state changes, assignments, edits and scans."""
        async with get_client() as c:
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            return await c.get(f"{path}/_history", params=_list_params(page, page_size))

    @app.tool()
    async def list_asset_related(
        asset_id: Annotated[str, "Asset ID"],
        relation: Annotated[
            str,
            "What to list: costs, contracts, depreciation_values, softwares (installed "
            "software), service_packs, network_adapters, asset_attachments, "
            "component_attachments, child_assets, asset_connections, "
            "business_service_connections. Which ones exist depends on the asset's type.",
        ],
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 50,
    ) -> dict[str, Any]:
        """List records attached to an asset, such as its costs, software, contracts or links."""
        if relation not in _RELATED:
            return {"error": f"Unknown relation '{relation}'; use one of {list(_RELATED)}"}
        async with get_client() as c:
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            return await c.get(f"{path}/{relation}", params=_list_params(page, page_size))

    @app.tool()
    async def add_asset_cost(
        asset_id: Annotated[str, "Asset ID"],
        amount: Annotated[str, "Cost amount, e.g. '149.00'"],
        cost_factor: Annotated[
            str,
            "Cost factor: 'Service Cost', 'Move/Change Cost', 'Disposal Cost' or 'Others'. "
            "Purchase cost is set with update_asset(purchase_cost=...) instead.",
        ] = "Service Cost",
        date: Annotated[str, "Date of the cost, YYYY-MM-DD (default today)"] = "",
        description: Annotated[str, "Description"] = "",
    ) -> dict[str, Any]:
        """Add a cost entry (service, move, disposal, other) to an asset."""
        cost: dict[str, Any] = {
            "amount": float(amount),
            "cost_factor": _ref(cost_factor),
            "date": _date(date) if date else {"value": str(int(time.time() * 1000))},
        }
        if description:
            cost["description"] = description
        async with get_client() as c:
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            return await c.post(f"{path}/costs", {"asset_sub_cost": cost})

    @app.tool()
    async def update_asset_cost(
        asset_id: Annotated[str, "Asset ID"],
        cost_id: Annotated[str, "Cost entry ID from list_asset_related(relation='costs')"],
        amount: Annotated[str, "New amount"] = "",
        cost_factor: Annotated[str, "New cost factor"] = "",
        date: Annotated[str, "New date, YYYY-MM-DD"] = "",
        description: Annotated[str, "New description"] = "",
    ) -> dict[str, Any]:
        """Update a cost entry on an asset."""
        cost: dict[str, Any] = {}
        if amount:
            cost["amount"] = float(amount)
        if cost_factor:
            cost["cost_factor"] = _ref(cost_factor)
        if date:
            cost["date"] = _date(date)
        if description:
            cost["description"] = description
        if not cost:
            return {"error": "Nothing to update: pass at least one field"}
        async with get_client() as c:
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            return await c.put(f"{path}/costs/{cost_id}", {"asset_sub_cost": cost})

    @app.tool()
    async def delete_asset_cost(
        asset_id: Annotated[str, "Asset ID"],
        cost_id: Annotated[str, "Cost entry ID"],
    ) -> dict[str, Any]:
        """Delete a cost entry from an asset."""
        async with get_client() as c:
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            return await c.delete(f"{path}/costs/{cost_id}")

    @app.tool()
    async def link_asset(
        asset_id: Annotated[str, "Parent asset ID"],
        other_asset_id: Annotated[str, "Asset ID to link to it"],
        relation: Annotated[
            str,
            "'connection' (connected asset), 'attachment' (attach an asset to a "
            "workstation) or 'component' (attach a component)",
        ] = "connection",
    ) -> dict[str, Any]:
        """Connect or attach another asset to an asset."""
        if relation not in _LINKS:
            return {"error": f"Unknown relation '{relation}'; use one of {list(_LINKS)}"}
        sub, key = _LINKS[relation]
        async with get_client() as c:
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            body = {key: {"child_asset": {"id": normalize_id(other_asset_id)}}}
            return await c.post(f"{path}/{sub}", body)

    @app.tool()
    async def unlink_asset(
        asset_id: Annotated[str, "Parent asset ID"],
        other_asset_id: Annotated[str, "Linked asset ID to remove"],
        relation: Annotated[str, "'connection', 'attachment' or 'component'"] = "connection",
    ) -> dict[str, Any]:
        """Remove a connected or attached asset from an asset."""
        if relation not in _LINKS:
            return {"error": f"Unknown relation '{relation}'; use one of {list(_LINKS)}"}
        sub, key = _LINKS[relation]
        async with get_client() as c:
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            # A DELETE on .../{sub}/{id} is "Invalid URL"; SDP wants the link body resent.
            body = {key: {"child_asset": {"id": normalize_id(other_asset_id)}}}
            return await c.delete(f"{path}/{sub}", body)

    @app.tool()
    async def link_asset_business_service(
        asset_id: Annotated[str, "Asset ID"],
        service: Annotated[str, "Service category name or ID, e.g. 'Email'"],
    ) -> dict[str, Any]:
        """Link an asset to a business service (service category)."""
        async with get_client() as c:
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            body = {"business_service_connection": {"service_category": _ref(service)}}
            return await c.post(f"{path}/business_service_connections", body)

    @app.tool()
    async def unlink_asset_business_service(
        asset_id: Annotated[str, "Asset ID"],
        service: Annotated[str, "Service category name or ID"],
    ) -> dict[str, Any]:
        """Remove an asset's link to a business service."""
        async with get_client() as c:
            path = await _typed_path(c, asset_id)
            if isinstance(path, dict):
                return path
            body = {"business_service_connection": {"service_category": _ref(service)}}
            return await c.delete(f"{path}/business_service_connections", body)

    @app.tool()
    async def set_request_assets(
        request_id: Annotated[str, "Request ID (e.g. RE-123 or 123)"],
        asset_ids: Annotated[list[str], "Asset IDs"],
        mode: Annotated[
            str, "'add' to the request's assets, 'remove' from them, or 'replace' them"
        ] = "add",
    ) -> dict[str, Any]:
        """Link assets to a request, unlink them, or replace the request's asset list."""
        if mode not in ("add", "remove", "replace"):
            return {"error": "mode must be 'add', 'remove' or 'replace'"}
        rid = normalize_id(request_id)
        wanted = [normalize_id(a) for a in asset_ids]
        async with get_client() as c:
            if mode == "replace":
                ids = wanted
            else:
                r = await c.get(f"/requests/{rid}")
                if "error" in r:
                    return r
                current = [str(a["id"]) for a in (r.get("request") or {}).get("assets") or []]
                if mode == "add":
                    ids = current + [a for a in wanted if a not in current]
                else:
                    ids = [a for a in current if a not in wanted]
            result = await c.put(
                f"/requests/{rid}", {"request": {"assets": [{"id": a} for a in ids]}}
            )
            if "error" in result:
                return result
            assets = (result.get("request") or {}).get("assets") or []
            return {
                "request_id": rid,
                "assets": [{"id": a.get("id"), "name": a.get("name")} for a in assets],
            }

    @app.tool()
    async def list_asset_states() -> dict[str, Any]:
        """List asset states (In Store, In Use, In Repair, etc.)."""
        async with get_client() as c:
            return await c.get("/asset_states", params=_list_params(1, 100))

    @app.tool()
    async def list_depreciation_types() -> dict[str, Any]:
        """List available asset depreciation methods."""
        async with get_client() as c:
            return await c.get("/depreciation_types")

    # ------------------------------------------------------------- workstations

    @app.tool()
    async def list_workstations(
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
        search: Annotated[str, "Workstation name contains this text"] = "",
    ) -> dict[str, Any]:
        """List workstation assets."""
        filters = [{"field": "name", "condition": "contains", "value": search}] if search else []
        async with get_client() as c:
            return await c.get("/workstations", params=_list_params(page, page_size, filters))

    @app.tool()
    async def get_workstation(
        workstation_id: Annotated[str, "Workstation ID"],
    ) -> dict[str, Any]:
        """Get a single workstation record by ID."""
        async with get_client() as c:
            return await c.get(f"/workstations/{normalize_id(workstation_id)}")

    # -------------------------------------------------------------------- loans

    @app.tool()
    async def list_asset_loans(
        status: Annotated[str, "'On Loan' or 'Closed'"] = "",
        loaned_to: Annotated[str, "Borrower's email address or display name"] = "",
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
    ) -> dict[str, Any]:
        """List asset loans."""
        filters: list[dict[str, Any]] = []
        if status:
            filters.append({"field": "status", "condition": "is", "value": status})
        if loaned_to:
            field = "loaned_to.email_id" if "@" in loaned_to else "loaned_to.name"
            filters.append({"field": field, "condition": "is", "value": loaned_to})
        async with get_client() as c:
            return await c.get(
                "/asset_loans",
                params=_list_params(page, page_size, filters, "created_on", "desc"),
            )

    @app.tool()
    async def get_asset_loan(
        loan_id: Annotated[str, "Loan ID"],
    ) -> dict[str, Any]:
        """Get an asset loan with its loaned assets."""
        async with get_client() as c:
            return await c.get(f"/asset_loans/{normalize_id(loan_id)}")

    @app.tool()
    async def create_asset_loan(
        asset_ids: Annotated[list[str], "IDs of the assets to loan (all from the same site)"],
        loaned_to: UserRef,
        end: Annotated[str, "Loan end, YYYY-MM-DD or ISO datetime"],
        start: Annotated[str, "Loan start, YYYY-MM-DD or ISO datetime (default now)"] = "",
        site: Annotated[str, "Site the assets belong to"] = "",
        department: Annotated[str, "Borrower's department"] = "",
        comments: Annotated[str, "Comments"] = "",
    ) -> dict[str, Any]:
        """Loan one or more assets to a user. Assets must be loanable and have
        retain_user_site off (see update_asset); the loan puts them In Use."""
        start_ms = date_to_epoch_ms(start) if start else str(int(time.time() * 1000))
        end_ms = date_to_epoch_ms(end, end_of_day=True)
        loan: dict[str, Any] = {
            "loaned_to": _user_ref(loaned_to),
            "start_time": {"value": start_ms},
            "end_time": {"value": end_ms},
            "extended_to": {"value": end_ms},
            "loaned_assets": [
                {
                    "asset": {"id": normalize_id(a)},
                    "start_time": {"value": start_ms},
                    "end_time": {"value": end_ms},
                }
                for a in asset_ids
            ],
        }
        if site:
            loan["site"] = _ref(site)
        if department:
            loan["department"] = _ref(department)
        if comments:
            loan["comments"] = comments
        async with get_client() as c:
            return await c.post("/asset_loans", {"asset_loan": loan})

    @app.tool()
    async def extend_asset_loan(
        loan_id: Annotated[str, "Loan ID"],
        extended_to: Annotated[str, "New end, YYYY-MM-DD or ISO datetime"],
        comments: Annotated[str, "Updated comments"] = "",
    ) -> dict[str, Any]:
        """Extend an asset loan's end date."""
        loan: dict[str, Any] = {"extended_to": _date(extended_to, end_of_day=True)}
        if comments:
            loan["comments"] = comments
        async with get_client() as c:
            return await c.put(f"/asset_loans/{normalize_id(loan_id)}", {"asset_loan": loan})

    @app.tool()
    async def return_loaned_asset(
        asset_id: Annotated[str, "ID of the loaned asset being returned"],
        state: Annotated[str, "State to return it to"] = "In Store",
        comment: Annotated[str, "Comment for the asset's state history"] = "",
    ) -> dict[str, Any]:
        """Return a loaned asset. SDP marks the loan item returned (and closes the loan
        once all its assets are back) when the asset leaves the In Use state."""
        # PUT on the loaned_asset record fails with "This asset is not loaned"; changing
        # the asset's state is what the UI's return does.
        aid = normalize_id(asset_id)
        body: dict[str, Any] = {"state": _ref(state)}
        if comment:
            body["state_history_comments"] = comment
        async with get_client() as c:
            before = await c.get(f"/assets/{aid}")
            if "error" in before:
                return before
            if not (before.get("asset") or {}).get("is_loaned"):
                return {"error": f"Asset {aid} is not on loan"}
            r = await c.put(f"/assets/{aid}", {"asset": body})
            if "error" in r:
                return r
            after = await c.get(f"/assets/{aid}")
            return {
                "asset_id": aid,
                "returned": not (after.get("asset") or {}).get("is_loaned", True),
                "state": ((after.get("asset") or {}).get("state") or {}).get("name"),
            }

    # ----------------------------------------------------------------- software

    @app.tool()
    async def list_software(
        search: Annotated[str, "Software name contains this text"] = "",
        software_type: Annotated[
            str,
            "Type: UnIdentified, Managed, Excluded, Prohibited, Freeware or Shareware",
        ] = "",
        category: Annotated[str, "Category name, e.g. 'Database'"] = "",
        manufacturer: Annotated[str, "Manufacturer name"] = "",
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
    ) -> dict[str, Any]:
        """List software discovered or added in the software inventory."""
        filters: list[dict[str, Any]] = []
        if search:
            filters.append({"field": "name", "condition": "contains", "value": search})
        if software_type:
            filters.append({"field": "type.name", "condition": "is", "value": software_type})
        if category:
            filters.append({"field": "category.name", "condition": "is", "value": category})
        if manufacturer:
            filters.append(
                {"field": "manufacturer.name", "condition": "is", "value": manufacturer}
            )
        async with get_client() as c:
            return await c.get("/softwares", params=_list_params(page, page_size, filters))

    @app.tool()
    async def get_software(
        software_id: Annotated[str, "Software ID"],
    ) -> dict[str, Any]:
        """Get a software record by ID."""
        async with get_client() as c:
            return await c.get(f"/softwares/{normalize_id(software_id)}")

    @app.tool()
    async def create_software(
        name: Annotated[str, "Software name"],
        manufacturer: Annotated[str, "Manufacturer name or ID"],
        software_type: Annotated[str, "Type name or ID (see list_software_lookups)"] = "Managed",
        category: Annotated[str, "Category name or ID"] = "Others",
        version: Annotated[str, "Product version"] = "",
        cost: Annotated[str, "Cost"] = "",
        description: Annotated[str, "Description"] = "",
    ) -> dict[str, Any]:
        """Add a software product to the software inventory."""
        software: dict[str, Any] = {
            "name": name,
            "manufacturer": _ref(manufacturer),
            "type": _ref(software_type),
            "category": _ref(category),
        }
        if version:
            software["product_version"] = version
        if cost:
            software["cost"] = float(cost)
        if description:
            software["description"] = description
        async with get_client() as c:
            return await c.post("/softwares", {"software": software})

    @app.tool()
    async def update_software(
        software_id: Annotated[str, "Software ID"],
        name: Annotated[str, "New name"] = "",
        software_type: Annotated[
            str, "New type, e.g. 'Managed', 'Prohibited', 'Freeware', 'Excluded'"
        ] = "",
        category: Annotated[str, "New category"] = "",
        manufacturer: Annotated[str, "New manufacturer"] = "",
        version: Annotated[str, "Product version"] = "",
        cost: Annotated[str, "Cost"] = "",
        description: Annotated[str, "Description"] = "",
    ) -> dict[str, Any]:
        """Update a software record, e.g. to mark it Managed or Prohibited."""
        software: dict[str, Any] = {}
        if name:
            software["name"] = name
        if software_type:
            software["type"] = _ref(software_type)
        if category:
            software["category"] = _ref(category)
        if manufacturer:
            software["manufacturer"] = _ref(manufacturer)
        if version:
            software["product_version"] = version
        if cost:
            software["cost"] = float(cost)
        if description:
            software["description"] = description
        if not software:
            return {"error": "Nothing to update: pass at least one field"}
        async with get_client() as c:
            return await c.put(
                f"/softwares/{normalize_id(software_id)}", {"software": software}
            )

    @app.tool()
    async def delete_software(
        software_id: Annotated[str, "Software ID"],
    ) -> dict[str, Any]:
        """Permanently delete a software record from the inventory."""
        async with get_client() as c:
            return await c.delete(f"/softwares/{normalize_id(software_id)}")

    @app.tool()
    async def list_software_installations(
        software_id: Annotated[str, "Only installations of this software ID"] = "",
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
    ) -> dict[str, Any]:
        """List software installations across workstations. For one asset's software use
        list_asset_related(relation='softwares')."""
        filters = (
            [{"field": "software.id", "condition": "is", "value": normalize_id(software_id)}]
            if software_id
            else []
        )
        async with get_client() as c:
            return await c.get(
                "/software_installations", params=_list_params(page, page_size, filters)
            )

    @app.tool()
    async def list_software_lookups(
        kind: Annotated[str, "'types', 'categories' or 'license_types'"],
    ) -> dict[str, Any]:
        """List software types, categories or license types."""
        path = _SOFTWARE_LOOKUPS.get(kind)
        if path is None:
            return {"error": f"Unknown kind '{kind}'; use one of {list(_SOFTWARE_LOOKUPS)}"}
        async with get_client() as c:
            return await c.get(path, params=_list_params(1, 100))

    # ------------------------------------------------------------------ vendors

    @app.tool()
    async def list_vendors(
        search: Annotated[str, "Vendor name contains this text"] = "",
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
    ) -> dict[str, Any]:
        """List vendors."""
        filters = [{"field": "name", "condition": "contains", "value": search}] if search else []
        async with get_client() as c:
            return await c.get(
                "/vendors", params=_list_params(page, page_size, filters, "name", "asc")
            )

    @app.tool()
    async def get_vendor(
        vendor_id: Annotated[str, "Vendor ID"],
    ) -> dict[str, Any]:
        """Get a vendor by ID."""
        async with get_client() as c:
            return await c.get(f"/vendors/{normalize_id(vendor_id)}")

    def _vendor_body(
        name: str,
        currency: str,
        contact_person: str,
        email: str,
        phone: str,
        fax: str,
        web_url: str,
        street: str,
        city: str,
        state: str,
        postal_code: str,
        country: str,
        description: str,
    ) -> dict[str, Any]:
        vendor: dict[str, Any] = {}
        for key, value in (
            ("name", name),
            ("contact_person", contact_person),
            ("email_id", email),
            ("phone", phone),
            ("fax", fax),
            ("web_url", web_url),
            ("street", street),
            ("city", city),
            ("state", state),
            ("postal_code", postal_code),
            ("country", country),
            ("description", description),
        ):
            if value:
                vendor[key] = value
        if currency:
            vendor["currency"] = _ref(currency)
        return vendor

    @app.tool()
    async def create_vendor(
        name: Annotated[str, "Vendor name"],
        currency: Annotated[str, "Currency name or ID"] = "US Dollar",
        contact_person: Annotated[str, "Contact person"] = "",
        email: Annotated[str, "Email address"] = "",
        phone: Annotated[str, "Phone"] = "",
        fax: Annotated[str, "Fax"] = "",
        web_url: Annotated[str, "Website"] = "",
        street: Annotated[str, "Street"] = "",
        city: Annotated[str, "City"] = "",
        state: Annotated[str, "State"] = "",
        postal_code: Annotated[str, "Postal code"] = "",
        country: Annotated[str, "Country"] = "",
        description: Annotated[str, "Description"] = "",
    ) -> dict[str, Any]:
        """Create a vendor."""
        body = _vendor_body(
            name, currency, contact_person, email, phone, fax, web_url,
            street, city, state, postal_code, country, description,
        )
        async with get_client() as c:
            return await c.post("/vendors", {"vendor": body})

    @app.tool()
    async def update_vendor(
        vendor_id: Annotated[str, "Vendor ID"],
        name: Annotated[str, "New name"] = "",
        currency: Annotated[str, "Currency name or ID"] = "",
        contact_person: Annotated[str, "Contact person"] = "",
        email: Annotated[str, "Email address"] = "",
        phone: Annotated[str, "Phone"] = "",
        fax: Annotated[str, "Fax"] = "",
        web_url: Annotated[str, "Website"] = "",
        street: Annotated[str, "Street"] = "",
        city: Annotated[str, "City"] = "",
        state: Annotated[str, "State"] = "",
        postal_code: Annotated[str, "Postal code"] = "",
        country: Annotated[str, "Country"] = "",
        description: Annotated[str, "Description"] = "",
    ) -> dict[str, Any]:
        """Update a vendor."""
        body = _vendor_body(
            name, currency, contact_person, email, phone, fax, web_url,
            street, city, state, postal_code, country, description,
        )
        if not body:
            return {"error": "Nothing to update: pass at least one field"}
        async with get_client() as c:
            return await c.put(f"/vendors/{normalize_id(vendor_id)}", {"vendor": body})

    @app.tool()
    async def delete_vendor(
        vendor_id: Annotated[str, "Vendor ID"],
    ) -> dict[str, Any]:
        """Delete a vendor."""
        async with get_client() as c:
            return await c.delete(f"/vendors/{normalize_id(vendor_id)}")

    # ----------------------------------------------------------------- products

    @app.tool()
    async def create_product(
        name: Annotated[str, "Product name, e.g. 'Dell Latitude 7450'"],
        product_type: Annotated[str, "Product type name or ID, e.g. 'Laptop'"],
        manufacturer: Annotated[str, "Manufacturer"] = "",
        part_no: Annotated[str, "Part number"] = "",
        cost: Annotated[str, "Default cost"] = "",
        description: Annotated[str, "Description"] = "",
    ) -> dict[str, Any]:
        """Create a product (the model an asset is an instance of)."""
        product: dict[str, Any] = {"name": name}
        if manufacturer:
            product["manufacturer"] = manufacturer
        if part_no:
            product["part_no"] = part_no
        if cost:
            product["cost"] = float(cost)
        if description:
            product["description"] = description
        async with get_client() as c:
            ref = await resolve_ref(c, "/product_types", "product_types", product_type)
            if "error" in ref:
                return ref
            product["all_product_type"] = ref
            return await c.post("/products", {"product": product})

    @app.tool()
    async def update_product(
        product_id: Annotated[str, "Product ID"],
        name: Annotated[str, "New name"] = "",
        manufacturer: Annotated[str, "Manufacturer"] = "",
        part_no: Annotated[str, "Part number"] = "",
        cost: Annotated[str, "Default cost"] = "",
        description: Annotated[str, "Description"] = "",
    ) -> dict[str, Any]:
        """Update a product."""
        product: dict[str, Any] = {}
        for key, value in (
            ("name", name),
            ("manufacturer", manufacturer),
            ("part_no", part_no),
            ("description", description),
        ):
            if value:
                product[key] = value
        if cost:
            product["cost"] = float(cost)
        if not product:
            return {"error": "Nothing to update: pass at least one field"}
        async with get_client() as c:
            return await c.put(f"/products/{normalize_id(product_id)}", {"product": product})

    @app.tool()
    async def delete_product(
        product_id: Annotated[str, "Product ID"],
    ) -> dict[str, Any]:
        """Delete a product."""
        async with get_client() as c:
            return await c.delete(f"/products/{normalize_id(product_id)}")
