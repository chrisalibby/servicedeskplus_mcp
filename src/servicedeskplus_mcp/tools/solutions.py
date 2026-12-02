"""Knowledge base / solutions tools for ServiceDesk Plus."""

import json
from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP

from ..client import SDPClient, get_client
from ._util import and_criteria, date_to_epoch_ms, resolve_ref, strip_cdata

_RELATED = {
    "related_solutions": "solution_relations",
    "associated_requests": "associated_requests",
    "history": "history",
    "attachments": "attachments",
}

_SEARCH_FIELDS = ("title", "keywords", "description")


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
        list_info["sort_order"] = sort_order or "desc"
    if filters:
        list_info["search_criteria"] = and_criteria(filters)
    return {"input_data": json.dumps({"list_info": list_info})}


async def _topic_ref(c: SDPClient, value: str) -> dict[str, Any]:
    return await resolve_ref(c, "/topics", "topics", value)


async def _owner_refs(c: SDPClient, owners: str) -> list[dict[str, Any]] | dict[str, Any]:
    # Owners are technicians; SDP only accepts them by id.
    refs: list[dict[str, Any]] = []
    for value in (v.strip() for v in owners.split(",")):
        if not value:
            continue
        field = "email_id" if "@" in value else "name"
        ref = await resolve_ref(c, "/solutions/owner", "owner", value, name_field=field)
        if "error" in ref:
            return ref
        refs.append(ref)
    return refs


async def _solution_body(
    c: SDPClient,
    title: str = "",
    description: str = "",
    topic: str = "",
    keywords: str = "",
    is_public: str = "",
    review_date: str = "",
    expiry_date: str = "",
    owners: str = "",
    approval_status: str = "",
) -> dict[str, Any]:
    solution: dict[str, Any] = {}
    if title:
        solution["title"] = title
    if description:
        solution["description"] = strip_cdata(description)
    if topic:
        ref = await _topic_ref(c, topic)
        if "error" in ref:
            return ref
        solution["topic"] = ref
    if keywords:
        solution["keywords"] = keywords
    if is_public:
        solution["is_public"] = is_public.lower() == "true"
    if review_date:
        solution["review_date"] = {"value": date_to_epoch_ms(review_date)}
    if expiry_date:
        solution["expiry_date"] = {"value": date_to_epoch_ms(expiry_date, end_of_day=True)}
    if owners:
        refs = await _owner_refs(c, owners)
        if isinstance(refs, dict):
            return refs
        solution["owner"] = refs
    if approval_status:
        solution["approval_status"] = {"name": approval_status}
    return {"solution": solution}


PublicFlag = Annotated[str, "'true' to show in the self-service portal, 'false' to hide"]
Owners = Annotated[str, "Comma-separated owner technicians (email or name)"]


def register(app: FastMCP) -> None:
    @app.tool()
    async def search_solutions(
        query: Annotated[str, "Text to search for"] = "",
        search_in: Annotated[str, "Field the query matches: title, keywords or description"] = (
            "title"
        ),
        topic: Annotated[str, "Topic name"] = "",
        approval_status: Annotated[str, "'Approved' or 'UnApproved'"] = "",
        public_only: Annotated[bool, "Only articles shown in the self-service portal"] = False,
        author_email: Annotated[str, "Email of the technician who created it"] = "",
        sort_field: Annotated[str, "e.g. created_time, last_updated_time, title"] = "",
        sort_order: Annotated[str, "asc or desc"] = "desc",
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 25,
    ) -> dict[str, Any]:
        """Search the knowledge base. All filters are optional and combine with AND."""
        if search_in not in _SEARCH_FIELDS:
            return {"error": f"search_in must be one of {', '.join(_SEARCH_FIELDS)}"}
        filters: list[dict[str, Any]] = []
        if query:
            filters.append({"field": search_in, "condition": "contains", "value": query})
        if topic:
            filters.append({"field": "topic.name", "condition": "is", "value": topic})
        if approval_status:
            filters.append(
                {"field": "approval_status.name", "condition": "is", "value": approval_status}
            )
        if public_only:
            filters.append({"field": "is_public", "condition": "is", "value": True})
        if author_email:
            filters.append(
                {"field": "created_by.email_id", "condition": "is", "value": author_email}
            )
        params = _list_params(page, page_size, filters, sort_field, sort_order)
        async with get_client() as c:
            return await c.get("/solutions", params=params)

    @app.tool()
    async def get_solution(
        solution_id: Annotated[str, "Solution/article ID"],
    ) -> dict[str, Any]:
        """Get a single knowledge base solution by ID."""
        async with get_client() as c:
            return await c.get(f"/solutions/{solution_id}")

    @app.tool()
    async def create_solution(
        title: Annotated[str, "Solution title"],
        description: Annotated[str, "Solution content (raw HTML is fine; no CDATA)"],
        topic: Annotated[str, "Topic name or ID (mandatory on this instance)"],
        keywords: Annotated[str, "Comma-separated keywords for search"] = "",
        is_public: PublicFlag = "",
        review_date: Annotated[str, "Review date (YYYY-MM-DD)"] = "",
        expiry_date: Annotated[str, "Expiry date (YYYY-MM-DD)"] = "",
        owners: Owners = "",
    ) -> dict[str, Any]:
        """Create a new knowledge base solution article."""
        async with get_client() as c:
            body = await _solution_body(
                c, title, description, topic, keywords, is_public, review_date, expiry_date,
                owners,
            )
            if "error" in body:
                return body
            return await c.post("/solutions", body)

    @app.tool()
    async def update_solution(
        solution_id: Annotated[str, "Solution/article ID"],
        title: Annotated[str, "Updated title"] = "",
        description: Annotated[str, "Updated content (raw HTML is fine; no CDATA)"] = "",
        topic: Annotated[str, "Topic name or ID"] = "",
        keywords: Annotated[str, "Comma-separated keywords for search"] = "",
        approval_status: Annotated[
            str,
            "'Approved' or 'UnApproved'. There is no separate approve/reject action on this "
            "instance; set it here.",
        ] = "",
        is_public: PublicFlag = "",
        review_date: Annotated[str, "Review date (YYYY-MM-DD)"] = "",
        expiry_date: Annotated[str, "Expiry date (YYYY-MM-DD)"] = "",
        owners: Annotated[str, "Comma-separated owner technicians; replaces the list"] = "",
    ) -> dict[str, Any]:
        """Update a knowledge base article, including approving or rejecting it."""
        async with get_client() as c:
            body = await _solution_body(
                c, title, description, topic, keywords, is_public, review_date, expiry_date,
                owners, approval_status,
            )
            if "error" in body:
                return body
            if not body["solution"]:
                return {"error": "Nothing to update"}
            return await c.put(f"/solutions/{solution_id}", body)

    @app.tool()
    async def delete_solution(
        solution_id: Annotated[str, "Solution/article ID to delete"],
    ) -> dict[str, Any]:
        """Permanently delete a knowledge base article (moves it to trash, then purges it)."""
        async with get_client() as c:
            trash_result = await c.delete(f"/solutions/{solution_id}/_move_to_trash")
            if "error" in trash_result:
                return trash_result
            return await c.delete(f"/solutions/{solution_id}")

    @app.tool()
    async def add_solution_attachment(
        solution_id: Annotated[str, "Solution/article ID"],
        file_path: Annotated[str, "Local path to the file to upload"],
        description: Annotated[str, "Optional description for the attachment"] = "",
    ) -> dict[str, Any]:
        """Upload a local file as an attachment on a knowledge base solution."""
        path = Path(file_path)
        content = path.read_bytes()
        files = {"input_file": (path.name, content, "application/octet-stream")}
        params = {"description": description} if description else None
        async with get_client() as c:
            return await c.post_multipart(f"/solutions/{solution_id}/upload", files, params)

    @app.tool()
    async def list_solution_related(
        solution_id: Annotated[str, "Solution/article ID"],
        relation: Annotated[
            str, "related_solutions, associated_requests, history or attachments"
        ],
    ) -> dict[str, Any]:
        """List records attached to an article: related articles, requests it was applied
        to, its change history, or its attachments."""
        sub = _RELATED.get(relation)
        if not sub:
            return {"error": f"relation must be one of {', '.join(_RELATED)}"}
        async with get_client() as c:
            return await c.get(f"/solutions/{solution_id}/{sub}")

    @app.tool()
    async def list_solution_comments(
        solution_id: Annotated[str, "Solution/article ID"],
    ) -> dict[str, Any]:
        """List the comments on a knowledge base article."""
        async with get_client() as c:
            return await c.get(f"/solutions/{solution_id}/comments")

    @app.tool()
    async def add_solution_comment(
        solution_id: Annotated[str, "Solution/article ID"],
        content: Annotated[str, "Comment text (HTML allowed)"],
        is_public: Annotated[bool, "Show the comment to requesters"] = False,
    ) -> dict[str, Any]:
        """Add a comment to a knowledge base article."""
        comment = {"content": strip_cdata(content), "is_public": is_public}
        async with get_client() as c:
            return await c.post(f"/solutions/{solution_id}/comments", {"comment": comment})

    @app.tool()
    async def update_solution_comment(
        solution_id: Annotated[str, "Solution/article ID"],
        comment_id: Annotated[str, "Comment ID"],
        content: Annotated[str, "New comment text"],
    ) -> dict[str, Any]:
        """Edit a comment on a knowledge base article."""
        async with get_client() as c:
            return await c.put(
                f"/solutions/{solution_id}/comments/{comment_id}",
                {"comment": {"content": strip_cdata(content)}},
            )

    @app.tool()
    async def delete_solution_comment(
        solution_id: Annotated[str, "Solution/article ID"],
        comment_id: Annotated[str, "Comment ID"],
    ) -> dict[str, Any]:
        """Delete a comment from a knowledge base article."""
        async with get_client() as c:
            return await c.delete(f"/solutions/{solution_id}/comments/{comment_id}")

    @app.tool()
    async def list_solution_topics(
        search: Annotated[str, "Text the topic name contains"] = "",
        page: Annotated[int, "Page number (1-based)"] = 1,
        page_size: Annotated[int, "Results per page (max 100)"] = 100,
    ) -> dict[str, Any]:
        """List knowledge base topics, with each topic's parent and article count."""
        filters = [{"field": "name", "condition": "contains", "value": search}] if search else []
        params = _list_params(page, page_size, filters)
        async with get_client() as c:
            return await c.get("/topics", params=params)

    @app.tool()
    async def get_solution_topic(
        topic_id: Annotated[str, "Topic ID"],
    ) -> dict[str, Any]:
        """Get one knowledge base topic."""
        async with get_client() as c:
            return await c.get(f"/topics/{topic_id}")

    @app.tool()
    async def create_solution_topic(
        name: Annotated[str, "Topic name"],
        parent: Annotated[str, "Parent topic name or ID, to create a sub-topic"] = "",
    ) -> dict[str, Any]:
        """Create a knowledge base topic."""
        topic: dict[str, Any] = {"name": name}
        async with get_client() as c:
            if parent:
                ref = await _topic_ref(c, parent)
                if "error" in ref:
                    return ref
                topic["parent"] = ref
            return await c.post("/topics", {"topic": topic})

    @app.tool()
    async def update_solution_topic(
        topic_id: Annotated[str, "Topic ID"],
        name: Annotated[str, "New name"] = "",
        parent: Annotated[str, "New parent topic name or ID"] = "",
    ) -> dict[str, Any]:
        """Rename a knowledge base topic or move it under another topic."""
        topic: dict[str, Any] = {}
        if name:
            topic["name"] = name
        async with get_client() as c:
            if parent:
                ref = await _topic_ref(c, parent)
                if "error" in ref:
                    return ref
                topic["parent"] = ref
            if not topic:
                return {"error": "Nothing to update"}
            return await c.put(f"/topics/{topic_id}", {"topic": topic})

    @app.tool()
    async def delete_solution_topic(
        topic_id: Annotated[str, "Topic ID"],
    ) -> dict[str, Any]:
        """Delete a knowledge base topic. SDP refuses while the topic still has articles."""
        async with get_client() as c:
            return await c.delete(f"/topics/{topic_id}")
