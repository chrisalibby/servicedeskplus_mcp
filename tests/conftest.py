"""Shared fixtures and helpers for the test suite."""

import json
import os
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
import respx

# Force test values: a real SDP_API_KEY exported in the shell (e.g. via Claude Code
# settings) would otherwise leak into unit tests. Integration tests read the real key
# back from SDP_LIVE_API_KEY.
if os.environ.get("SDP_API_KEY") and "SDP_LIVE_API_KEY" not in os.environ:
    os.environ["SDP_LIVE_API_KEY"] = os.environ["SDP_API_KEY"]
os.environ["SDP_SERVER"] = "sdp.test.local"
os.environ["SDP_PORT"] = "8080"
os.environ["SDP_API_KEY"] = "test-api-key"
os.environ["SDP_PORTAL_ID"] = ""
os.environ["SDP_TIMEZONE"] = "UTC"
os.environ["SDP_DEFAULT_CLOSURE_CODE"] = ""

BASE = "http://sdp.test.local:8080/api/v3"


def decode_body(call: Any) -> dict[str, Any]:
    """Decode the input_data JSON from a POST/PUT form body."""
    raw: str = call.request.content.decode()
    return json.loads(parse_qs(raw)["input_data"][0])


def decode_get_params(call: Any) -> dict[str, Any]:
    """Decode the input_data JSON from a GET query string."""
    qs = parse_qs(urlparse(str(call.request.url)).query)
    return json.loads(qs["input_data"][0])


def get_tool(name: str) -> Any:
    """Return a registered MCP tool function by name."""
    from servicedeskplus_mcp.server import mcp
    tools = mcp._tool_manager.list_tools()  # type: ignore[attr-defined]
    return next(t for t in tools if t.name == name)


@pytest.fixture(autouse=True)
def _fast_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip retry backoff sleeps in unit tests."""
    monkeypatch.setattr("servicedeskplus_mcp.client._RETRY_BACKOFF", 0.0)


@pytest.fixture
def sdp_mock() -> Any:
    """Active respx router that intercepts all httpx requests."""
    with respx.mock(base_url=BASE) as router:
        yield router
