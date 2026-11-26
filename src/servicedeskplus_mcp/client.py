"""Async httpx client wrapper for ServiceDesk Plus API v3."""

import asyncio
import json
from contextvars import ContextVar
from typing import Any, cast

import httpx

from .auth import get_headers
from .config import settings

request_api_key: ContextVar[str] = ContextVar("sdp_api_key", default="")

_GET_RETRIES = 2
_RETRY_BACKOFF = 1.0
# Total time budget for one GET across all retries, as a multiple of SDP_TIMEOUT.
# Without it, three full timeouts in a row stalled callers for several minutes.
_GET_BUDGET = 1.5

_INDETERMINATE_MESSAGE = (
    "The write may have been applied on the server — verify before retrying to avoid duplicates."
)


def _indeterminate_error(kind: str) -> dict[str, Any]:
    return {
        "error": f"{kind} request timed out — check SDP_SERVER and SDP_TIMEOUT",
        "indeterminate": True,
        "message": _INDETERMINATE_MESSAGE,
    }


def _where(resp: httpx.Response) -> str:
    return f"{resp.request.method} {resp.request.url.path}"


def _sdp_error(resp: httpx.Response) -> dict[str, Any]:
    """Extract human-readable error text from an SDP error response."""
    try:
        body = cast(dict[str, Any], resp.json())
        raw_rs = body.get("response_status", {})
        rs = cast(
            dict[str, Any],
            (raw_rs[0] if raw_rs else {}) if isinstance(raw_rs, list) else raw_rs,
        )
        messages = cast(list[dict[str, Any]], rs.get("messages", []))
        text = "; ".join(str(m.get("message", "")) for m in messages if m.get("message"))
        return {
            "error": text or f"HTTP {resp.status_code}",
            "status_code": resp.status_code,
            "request": _where(resp),
            "response_status": rs,
        }
    except Exception:
        return {
            "error": f"HTTP {resp.status_code}",
            "status_code": resp.status_code,
            "request": _where(resp),
            "body": resp.text[:500],
        }


def _json_result(resp: httpx.Response) -> dict[str, Any]:
    if not resp.is_success:
        return _sdp_error(resp)
    try:
        result = resp.json()
    except ValueError:
        return {
            "error": "SDP returned a non-JSON response — usually a wrong route or payload shape",
            "status_code": resp.status_code,
            "request": _where(resp),
            "body": resp.text[:500],
        }
    if not isinstance(result, dict):
        return {"result": result}
    return cast(dict[str, Any], result)


class SDPClient:
    def __init__(self) -> None:
        api_key = request_api_key.get() or settings.SDP_API_KEY
        self._headers = get_headers(api_key)
        self._client = httpx.AsyncClient(
            base_url=settings.base_url,
            headers=self._headers,
            timeout=httpx.Timeout(
                connect=10.0,
                read=settings.SDP_TIMEOUT,
                write=settings.SDP_TIMEOUT,
                pool=10.0,
            ),
            verify=settings.SDP_VERIFY_SSL,
        )

    async def __aenter__(self) -> "SDPClient":
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self._client.aclose()

    def _encode(self, data: dict[str, Any]) -> dict[str, str]:
        return {"input_data": json.dumps(data)}

    async def _get_response(
        self, path: str, params: dict[str, Any] | None = None
    ) -> httpx.Response | dict[str, Any]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + settings.SDP_TIMEOUT * _GET_BUDGET
        for attempt in range(_GET_RETRIES + 1):
            remaining = max(deadline - loop.time(), 1.0)
            timeout = httpx.Timeout(remaining, connect=min(10.0, remaining))
            try:
                return await self._client.get(path, params=params, timeout=timeout)
            except (httpx.ConnectError, httpx.TimeoutException) as exc:
                backoff = _RETRY_BACKOFF * (attempt + 1)
                if attempt < _GET_RETRIES and deadline - loop.time() > backoff + 1.0:
                    await asyncio.sleep(backoff)
                    continue
                if isinstance(exc, httpx.ConnectError):
                    return {"error": f"Cannot connect to SDP: {exc}", "request": f"GET {path}"}
                return {
                    "error": "Request timed out — check SDP_SERVER and SDP_TIMEOUT",
                    "request": f"GET {path}",
                }
        return {"error": "Request failed after retries", "request": f"GET {path}"}

    async def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = await self._get_response(path, params)
        if isinstance(resp, dict):
            return resp
        return _json_result(resp)

    async def get_binary(self, path: str) -> dict[str, Any]:
        resp = await self._get_response(path)
        if isinstance(resp, dict):
            return resp
        if not resp.is_success:
            return _sdp_error(resp)
        return {"content": resp.content, "content_type": resp.headers.get("content-type", "")}

    async def post_multipart(
        self,
        path: str,
        files: dict[str, tuple[str, bytes, str]],
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            resp = await self._client.put(path, files=files, params=data)
        except httpx.ConnectError as exc:
            return {"error": f"Cannot connect to SDP: {exc}"}
        except httpx.TimeoutException:
            return _indeterminate_error("PUT")
        return _json_result(resp)

    async def post(self, path: str, data: dict[str, Any]) -> dict[str, Any]:
        try:
            resp = await self._client.post(
                path,
                data=self._encode(data),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.ConnectError as exc:
            return {"error": f"Cannot connect to SDP: {exc}"}
        except httpx.TimeoutException:
            return _indeterminate_error("POST")
        return _json_result(resp)

    async def put(self, path: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            if data is not None:
                resp = await self._client.put(
                    path,
                    data=self._encode(data),
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
            else:
                resp = await self._client.put(path)
        except httpx.ConnectError as exc:
            return {"error": f"Cannot connect to SDP: {exc}"}
        except httpx.TimeoutException:
            return _indeterminate_error("PUT")
        return _json_result(resp)

    async def delete(self, path: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            if data is not None:
                resp = await self._client.request(
                    "DELETE",
                    path,
                    data=self._encode(data),
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
            else:
                resp = await self._client.delete(path)
        except httpx.ConnectError as exc:
            return {"error": f"Cannot connect to SDP: {exc}"}
        except httpx.TimeoutException:
            return _indeterminate_error("DELETE")
        return _json_result(resp)


def get_client() -> SDPClient:
    return SDPClient()
