"""Task tools that work across modules: standalone tasks plus request, problem, change,
project and release tasks (actions, dependencies, attachments, cross-module listing)."""

import base64
import json
from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP

from ..client import get_client
from ._util import and_criteria, date_to_epoch_ms, normalize_id, strip_cdata, technician_ref

_PARENTS = {
    "request": "requests",
    "problem": "problems",
    "change": "changes",
    "project": "projects",
    "release": "releases",
}

ParentModule = Annotated[
    str,
    "Parent module: request, problem, change, project or release. Leave empty for a "
    "standalone (general) task.",
]
ParentId = Annotated[str, "Parent record ID (e.g. RE-123 or 123); required with parent_module"]


def _tasks_path(parent_module: str, parent_id: str) -> str | dict[str, Any]:
    if not parent_module:
        return "/tasks"
    plural = _PARENTS.get(parent_module.strip().lower())
    if plural is None:
        return {"error": f"Unknown parent_module '{parent_module}'; use one of {sorted(_PARENTS)}"}
    if not parent_id:
        return {"error": "parent_id is required when parent_module is set"}
    return f"/{plural}/{normalize_id(parent_id)}/tasks"


def _dependencies_path(parent_module: str, parent_id: str) -> str | dict[str, Any]:
    path = _tasks_path(parent_module, parent_id)
    if isinstance(path, dict):
        return path
    if path == "/tasks":
        return {"error": "Task dependencies exist only on request, problem, change, project "
                "or release tasks; set parent_module and parent_id"}
    return path.removesuffix("/tasks") + "/task_dependencies"


async def _build_task(
    title: str = "",
    description: str = "",
    owner: str = "",
    group: str = "",
    priority: str = "",
    task_type: str = "",
    status: str = "",
    scheduled_start: str = "",
    scheduled_end: str = "",
    estimated_hours: float | None = None,
    percentage_completion: int | None = None,
    stage_id: str = "",
) -> dict[str, Any]:
    task: dict[str, Any] = {}
    if title:
        task["title"] = title
    if description:
        task["description"] = strip_cdata(description)
    if owner:
        ref = await technician_ref(owner)
        if "error" in ref:
            return ref
        task["owner"] = ref
    if group:
        task["group"] = {"id": group} if group.isdigit() else {"name": group}
    if priority:
        task["priority"] = {"id": priority} if priority.isdigit() else {"name": priority}
    if task_type:
        task["type"] = {"name": task_type}
    if status:
        task["status"] = {"name": status}
    if scheduled_start:
        task["scheduled_start_time"] = {"value": date_to_epoch_ms(scheduled_start)}
    if scheduled_end:
        task["scheduled_end_time"] = {"value": date_to_epoch_ms(scheduled_end, end_of_day=True)}
    if estimated_hours is not None:
        minutes = round(estimated_hours * 60)
        task["estimated_effort"] = {
            "days": "0", "hours": str(minutes // 60), "minutes": str(minutes % 60)
        }
    if percentage_completion is not None:
        task["percentage_completion"] = percentage_completion
    if stage_id:
        task["stage"] = {"id": stage_id}
    return {"task": task}


def register(app: FastMCP) -> None:
    @app.tool()
    async def list_tasks(
        owner: Annotated[str, "Filter by owner: technician email or display name"] = "",
        status: Annotated[str, "Filter by status name, e.g. 'Open', 'Closed'"] = "",
        search: Annotated[str, "Filter by title containing this text"] = "",
        due_before: Annotated[
            str, "Tasks scheduled to end before this date (YYYY-MM-DD, instance timezone)"
        ] = "",
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
    ) -> dict[str, Any]:
        """List tasks across every module (requests, projects, problems, changes, releases
        and standalone), newest first. Each task's request/project/problem/change field
        names its parent. All filters combine (AND)."""
        filters: list[dict[str, Any]] = []
        if owner:
            field = "owner.email_id" if "@" in owner else "owner.name"
            filters.append({"field": field, "condition": "is", "value": owner})
        if status:
            filters.append({"field": "status.name", "condition": "is", "value": status})
        if search:
            filters.append({"field": "title", "condition": "contains", "value": search})
        if due_before:
            filters.append({
                "field": "scheduled_end_time", "condition": "lt",
                "value": date_to_epoch_ms(due_before),
            })
        list_info: dict[str, Any] = {
            "start_index": (page - 1) * page_size + 1,
            "row_count": page_size,
            "get_total_count": True,
        }
        if filters:
            list_info["search_criteria"] = and_criteria(filters)
        params = {"input_data": json.dumps({"list_info": list_info})}
        async with get_client() as c:
            return await c.get("/tasks", params=params)

    @app.tool()
    async def get_task(
        task_id: Annotated[str, "Task ID"],
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
    ) -> dict[str, Any]:
        """Get one task. Tasks that belong to a request, problem, change, project or
        release need parent_module and parent_id (GET /tasks/{id} rejects them)."""
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        async with get_client() as c:
            return await c.get(f"{base}/{normalize_id(task_id)}")

    @app.tool()
    async def create_task(
        title: Annotated[str, "Task title"],
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
        description: Annotated[str, "Description (HTML supported)"] = "",
        owner: Annotated[str, "Owner: technician email, display name, or ID"] = "",
        group: Annotated[str, "Technician group name or ID"] = "",
        priority: Annotated[str, "Priority name or ID"] = "",
        task_type: Annotated[str, "Task type name"] = "",
        status: Annotated[str, "Status name, e.g. 'Open'"] = "",
        scheduled_start: Annotated[str, "Scheduled start (YYYY-MM-DD or ISO datetime)"] = "",
        scheduled_end: Annotated[
            str, "Scheduled end (YYYY-MM-DD = end of that day, or ISO datetime)"
        ] = "",
        estimated_hours: Annotated[float | None, "Estimated effort in hours"] = None,
        stage_id: Annotated[
            str, "Stage ID; required for release tasks (e.g. '2' = Planning)"
        ] = "",
    ) -> dict[str, Any]:
        """Create a task, standalone or under a request, problem, change, project or release.
        Supports owner, group, priority, type, schedule and estimated effort."""
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        data = await _build_task(
            title, description, owner, group, priority, task_type, status,
            scheduled_start, scheduled_end, estimated_hours, None, stage_id,
        )
        if "error" in data:
            return data
        async with get_client() as c:
            return await c.post(base, data)

    @app.tool()
    async def update_task(
        task_id: Annotated[str, "Task ID"],
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
        title: Annotated[str, "New title"] = "",
        description: Annotated[str, "New description (HTML supported)"] = "",
        owner: Annotated[str, "New owner: technician email, display name, or ID"] = "",
        group: Annotated[str, "New technician group name or ID"] = "",
        priority: Annotated[str, "New priority name"] = "",
        task_type: Annotated[str, "New task type name"] = "",
        status: Annotated[str, "New status name, e.g. 'In Progress', 'Closed'"] = "",
        scheduled_start: Annotated[str, "New scheduled start (YYYY-MM-DD or ISO)"] = "",
        scheduled_end: Annotated[str, "New scheduled end (YYYY-MM-DD or ISO)"] = "",
        estimated_hours: Annotated[float | None, "New estimated effort in hours"] = None,
        percentage_completion: Annotated[int | None, "Progress, 0-100"] = None,
    ) -> dict[str, Any]:
        """Update any task, standalone or under a request, problem, change, project or
        release. Only the fields you pass are changed."""
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        data = await _build_task(
            title, description, owner, group, priority, task_type, status,
            scheduled_start, scheduled_end, estimated_hours, percentage_completion,
        )
        if "error" in data:
            return data
        if not data["task"]:
            return {"error": "Nothing to update; pass at least one field"}
        async with get_client() as c:
            return await c.put(f"{base}/{normalize_id(task_id)}", data)

    @app.tool()
    async def delete_task(
        task_id: Annotated[str, "Task ID"],
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
    ) -> dict[str, Any]:
        """Permanently delete a task (no trash)."""
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        async with get_client() as c:
            return await c.delete(f"{base}/{normalize_id(task_id)}")

    @app.tool()
    async def close_task(
        task_id: Annotated[str, "Task ID"],
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
    ) -> dict[str, Any]:
        """Close a task (sets it to Closed, 100% complete, and records the end time)."""
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        async with get_client() as c:
            return await c.put(f"{base}/{normalize_id(task_id)}/_close")

    @app.tool()
    async def trigger_task(
        task_id: Annotated[str, "Task ID"],
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
    ) -> dict[str, Any]:
        """Trigger a task: starts a task that is waiting on a dependency or a workflow."""
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        async with get_client() as c:
            return await c.put(f"{base}/{normalize_id(task_id)}/_trigger")

    @app.tool()
    async def assign_task(
        task_id: Annotated[str, "Task ID"],
        owner: Annotated[str, "Owner: technician email, display name, or ID"] = "",
        group: Annotated[str, "Technician group name or ID"] = "",
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
        mark_only: Annotated[
            bool,
            "Set the marked owner/group instead of the owner; SDP only allows this on a "
            "task that has no owner yet",
        ] = False,
    ) -> dict[str, Any]:
        """Assign a task's owner and/or group, or with mark_only its marked owner/group."""
        if not owner and not group:
            return {"error": "Pass owner, group, or both"}
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        prefix = "marked_" if mark_only else ""
        task: dict[str, Any] = {}
        if owner:
            ref = await technician_ref(owner)
            if "error" in ref:
                return ref
            task[f"{prefix}owner"] = ref
        if group:
            task[f"{prefix}group"] = {"id": group} if group.isdigit() else {"name": group}
        action = "_mark" if mark_only else "_assign"
        async with get_client() as c:
            return await c.put(f"{base}/{normalize_id(task_id)}/{action}", {"task": task})

    @app.tool()
    async def list_task_dependencies(
        parent_module: Annotated[str, "Parent module: request, problem, change, project, release"],
        parent_id: Annotated[str, "Parent record ID"],
    ) -> dict[str, Any]:
        """List task dependencies (which task must finish before another starts) on a record."""
        path = _dependencies_path(parent_module, parent_id)
        if isinstance(path, dict):
            return path
        async with get_client() as c:
            return await c.get(path)

    @app.tool()
    async def add_task_dependency(
        parent_module: Annotated[str, "Parent module: request, problem, change, project, release"],
        parent_id: Annotated[str, "Parent record ID"],
        parent_task_id: Annotated[str, "Task that must finish first"],
        child_task_id: Annotated[str, "Task that waits on the parent task"],
    ) -> dict[str, Any]:
        """Make one task depend on another within the same record."""
        path = _dependencies_path(parent_module, parent_id)
        if isinstance(path, dict):
            return path
        data = {"task_dependency": {
            "parent_task": {"id": normalize_id(parent_task_id)},
            "child_task": {"id": normalize_id(child_task_id)},
        }}
        async with get_client() as c:
            return await c.post(path, data)

    @app.tool()
    async def remove_task_dependency(
        parent_module: Annotated[str, "Parent module: request, problem, change, project, release"],
        parent_id: Annotated[str, "Parent record ID"],
        dependency_id: Annotated[str, "Dependency ID (from list_task_dependencies)"],
    ) -> dict[str, Any]:
        """Remove a task dependency."""
        path = _dependencies_path(parent_module, parent_id)
        if isinstance(path, dict):
            return path
        async with get_client() as c:
            return await c.delete(f"{path}/{normalize_id(dependency_id)}")

    @app.tool()
    async def list_task_attachments(
        task_id: Annotated[str, "Task ID"],
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
    ) -> dict[str, Any]:
        """List a task's attachments (ID, name, size)."""
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        tid = normalize_id(task_id)
        async with get_client() as c:
            if base == "/tasks":
                return await c.get(f"/tasks/{tid}/attachments")
            task = await c.get(f"{base}/{tid}")
            if "error" in task:
                return task
            return {"attachments": task.get("task", {}).get("attachments", [])}

    @app.tool()
    async def get_task_attachment_content(
        task_id: Annotated[str, "Task ID"],
        attachment_id: Annotated[str, "Attachment ID (from list_task_attachments)"],
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
        save_to_path: Annotated[
            str, "If set, write the file here and omit the base64 content"
        ] = "",
    ) -> dict[str, Any]:
        """Download a task attachment."""
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        path = f"{base}/{normalize_id(task_id)}/attachments/{attachment_id}/_download"
        async with get_client() as c:
            result = await c.get_binary(path)
        if "error" in result:
            return result
        content: bytes = result["content"]
        if save_to_path:
            Path(save_to_path).write_bytes(content)
            return {"saved_to": save_to_path, "size": len(content)}
        return {"size": len(content), "content_base64": base64.b64encode(content).decode("ascii")}

    @app.tool()
    async def delete_task_attachment(
        task_id: Annotated[str, "Task ID"],
        attachment_id: Annotated[str, "Attachment ID"],
        parent_module: ParentModule = "",
        parent_id: ParentId = "",
    ) -> dict[str, Any]:
        """Permanently delete a task attachment."""
        base = _tasks_path(parent_module, parent_id)
        if isinstance(base, dict):
            return base
        async with get_client() as c:
            return await c.delete(f"{base}/{normalize_id(task_id)}/attachments/{attachment_id}")
