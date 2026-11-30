"""Contact (user directory) tools for ServiceDesk Plus, backed by /users."""

import json
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP

from ..client import SDPClient, get_client
from ._util import and_criteria

_SUMMARY_FIELDS = (
    "id",
    "name",
    "email_id",
    "login_name",
    "jobtitle",
    "phone",
    "mobile",
    "extension",
    "employee_id",
    "is_vipuser",
    "is_technician",
    "status",
)


def _summary(user: dict[str, Any]) -> dict[str, Any]:
    out = {k: user.get(k) for k in _SUMMARY_FIELDS if user.get(k) not in (None, "")}
    for key in ("department", "site", "reporting_to"):
        ref = user.get(key)
        if isinstance(ref, dict) and ref.get("name"):
            out[key] = ref["name"]
    manager = user.get("reporting_to")
    if isinstance(manager, dict) and manager.get("email_id"):
        out["reporting_to_email"] = manager["email_id"]
    return out


def _ref(value: str) -> dict[str, str]:
    return {"id": value} if value.isdigit() else {"name": value}


async def _find(c: SDPClient, field: str, value: str) -> dict[str, Any]:
    criteria = [{"field": field, "condition": "is", "value": value}]
    params = {
        "input_data": json.dumps({"list_info": {"row_count": 5, "search_criteria": criteria}})
    }
    return await c.get("/users", params=params)


def register(app: FastMCP) -> None:
    @app.tool()
    async def list_contacts(
        search: Annotated[str, "Text the contact's name contains"] = "",
        email: Annotated[str, "Exact email address"] = "",
        login_name: Annotated[str, "Exact login (AD username)"] = "",
        department: Annotated[str, "Department name"] = "",
        site: Annotated[str, "Site name"] = "",
        job_title: Annotated[str, "Text the job title contains"] = "",
        manager_email: Annotated[str, "Email of the contact's manager (reporting_to)"] = "",
        phone: Annotated[str, "Digits the mobile number contains"] = "",
        vip_only: Annotated[bool, "Only VIP users"] = False,
        full_details: Annotated[bool, "Return SDP's full records instead of a summary"] = False,
        sort_field: Annotated[str, "Field to sort by"] = "name",
        sort_order: Annotated[str, "asc or desc"] = "asc",
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
    ) -> dict[str, Any]:
        """List contacts (SDP users and requesters) with optional filters."""
        filters: list[dict[str, Any]] = []
        for field, condition, value in (
            ("name", "contains", search),
            ("email_id", "is", email),
            ("login_name", "is", login_name),
            ("department.name", "is", department),
            ("site.name", "is", site),
            ("jobtitle", "contains", job_title),
            ("reporting_to.email_id", "is", manager_email),
            ("mobile", "contains", phone),
        ):
            if value:
                filters.append({"field": field, "condition": condition, "value": value})
        if vip_only:
            filters.append({"field": "is_vipuser", "condition": "is", "value": True})
        list_info: dict[str, Any] = {
            "start_index": (page - 1) * page_size + 1,
            "row_count": page_size,
            "get_total_count": True,
            "sort_field": sort_field,
            "sort_order": sort_order,
        }
        if filters:
            list_info["search_criteria"] = and_criteria(filters)
        params = {"input_data": json.dumps({"list_info": list_info})}
        async with get_client() as c:
            result = await c.get("/users", params=params)
        if "error" in result or full_details:
            return result
        return {
            "contacts": [_summary(u) for u in result.get("users", [])],
            "total_count": (result.get("list_info") or {}).get("total_count"),
            "has_more_rows": (result.get("list_info") or {}).get("has_more_rows"),
        }

    @app.tool()
    async def get_contact(
        contact: Annotated[str, "Contact ID, email address or login name"],
    ) -> dict[str, Any]:
        """Get one contact's full record by ID, email or login name."""
        async with get_client() as c:
            if contact.isdigit():
                return await c.get(f"/users/{contact}")
            field = "email_id" if "@" in contact else "login_name"
            found = await _find(c, field, contact)
            if "error" in found:
                return found
            users = found.get("users", [])
            if not users:
                return {"error": f"No contact with {field} {contact!r}"}
            if len(users) > 1:
                return {
                    "error": f"{len(users)} contacts match {field} {contact!r}; use an ID",
                    "matches": [_summary(u) for u in users],
                }
            return await c.get(f"/users/{users[0]['id']}")

    @app.tool()
    async def create_contact(
        name: Annotated[str, "Display name"],
        email: Annotated[str, "Email address"] = "",
        first_name: Annotated[str, "First name"] = "",
        last_name: Annotated[str, "Last name"] = "",
        job_title: Annotated[str, "Job title"] = "",
        department: Annotated[str, "Department name or ID (sets the site too)"] = "",
        phone: Annotated[str, "Phone"] = "",
        mobile: Annotated[str, "Mobile"] = "",
        extension: Annotated[str, "Phone extension"] = "",
        employee_id: Annotated[str, "Employee ID"] = "",
        manager: Annotated[str, "Manager's email or numeric user ID (not a name)"] = "",
        vip: Annotated[bool, "Mark as a VIP user"] = False,
        description: Annotated[str, "Description"] = "",
    ) -> dict[str, Any]:
        """Create a contact. SDP can't edit most contact fields or delete a contact
        through the API afterwards, so check the details first."""
        if manager and "@" not in manager and not manager.isdigit():
            return {"error": "manager must be an email address or numeric user ID"}
        user: dict[str, Any] = {"name": name}
        for key, value in (
            ("email_id", email),
            ("first_name", first_name),
            ("last_name", last_name),
            ("jobtitle", job_title),
            ("phone", phone),
            ("mobile", mobile),
            ("extension", extension),
            ("employee_id", employee_id),
            ("description", description),
        ):
            if value:
                user[key] = value
        if department:
            user["department"] = _ref(department)
        if manager:
            user["reporting_to"] = {"email_id": manager} if "@" in manager else {"id": manager}
        if vip:
            user["is_vipuser"] = True
        async with get_client() as c:
            if email:
                existing = await _find(c, "email_id", email)
                if existing.get("users"):
                    return {
                        "error": f"A contact with email {email} already exists",
                        "matches": [_summary(u) for u in existing["users"]],
                    }
            return await c.post("/users", {"user": user})

    @app.tool()
    async def update_contact(
        contact_id: Annotated[str, "Contact (user) ID"],
        cost_per_hour: Annotated[str, "Cost per hour"] = "",
        service_request_approver: Annotated[
            str, "'true' or 'false': can approve service requests"
        ] = "",
        udf_fields: Annotated[str, "JSON object of user custom fields"] = "",
    ) -> dict[str, Any]:
        """Update the contact fields SDP allows. Name, email, phone, title, department,
        manager, VIP and employee ID are directory fields SDP won't change through
        the API."""
        user: dict[str, Any] = {}
        if cost_per_hour:
            user["cost_per_hour"] = cost_per_hour
        if service_request_approver:
            user["service_request_approver"] = service_request_approver.lower() == "true"
        if udf_fields:
            try:
                user["user_udf_fields"] = json.loads(udf_fields)
            except json.JSONDecodeError as exc:
                return {"error": f"udf_fields is not valid JSON: {exc}"}
        if not user:
            return {"error": "Nothing to update"}
        async with get_client() as c:
            return await c.put(f"/users/{contact_id}", {"user": user})
