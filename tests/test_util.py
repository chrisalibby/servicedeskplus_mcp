"""Unit tests for shared tool helpers."""

import httpx
import pytest
import respx

from servicedeskplus_mcp.client import get_client
from servicedeskplus_mcp.config import settings
from servicedeskplus_mcp.tools._util import (
    and_criteria,
    date_to_epoch_ms,
    normalize_id,
    resolve_ref,
    strip_cdata,
    technician_ref,
)

from .conftest import BASE


def test_strip_cdata_wrapped() -> None:
    assert strip_cdata("<![CDATA[<b>hi</b>]]>") == "<b>hi</b>"


def test_strip_cdata_stray_trailing() -> None:
    assert strip_cdata("<b>hi</b>]]>") == "<b>hi</b>"


def test_strip_cdata_plain_text_untouched() -> None:
    assert strip_cdata("plain <b>html</b>") == "plain <b>html</b>"


def test_strip_cdata_multiple_sections() -> None:
    assert strip_cdata("<![CDATA[a]]> and <![CDATA[b]]>") == "a and b"


def test_normalize_id_plain() -> None:
    assert normalize_id("42") == "42"


def test_normalize_id_re_prefix() -> None:
    assert normalize_id("RE-1234") == "1234"


def test_normalize_id_hash_prefix() -> None:
    assert normalize_id("#567") == "567"


def test_normalize_id_no_digits_passthrough() -> None:
    assert normalize_id("abc") == "abc"


@respx.mock
async def test_resolve_ref_numeric_skips_lookup() -> None:
    async with get_client() as c:
        result = await resolve_ref(c, "/urgencies", "urgencies", "5")
    assert result == {"id": "5"}


@respx.mock
async def test_resolve_ref_exact_name_match() -> None:
    respx.get(f"{BASE}/urgencies").mock(
        return_value=httpx.Response(200, json={
            "urgencies": [{"id": "2", "name": "Normal"}]
        })
    )
    async with get_client() as c:
        result = await resolve_ref(c, "/urgencies", "urgencies", "normal")
    assert result == {"id": "2"}


@respx.mock
async def test_resolve_ref_ambiguous_lists_matches() -> None:
    respx.get(f"{BASE}/products").mock(
        return_value=httpx.Response(200, json={
            "products": [
                {"id": "1", "name": "EliteBook 840 G8"},
                {"id": "2", "name": "EliteBook 840 G9"},
            ]
        })
    )
    async with get_client() as c:
        result = await resolve_ref(c, "/products", "products", "EliteBook")
    assert "error" in result
    assert "EliteBook 840 G8" in result["error"]


@respx.mock
async def test_resolve_ref_no_match() -> None:
    respx.get(f"{BASE}/products").mock(
        return_value=httpx.Response(200, json={"products": []})
    )
    async with get_client() as c:
        result = await resolve_ref(c, "/products", "products", "Nothing")
    assert "error" in result
    assert "No match" in result["error"]


def test_and_criteria_marks_all_but_first() -> None:
    a = {"field": "status.name", "condition": "is", "value": "Open"}
    b = {"field": "created_time", "condition": "gt", "value": "1"}
    c = {"field": "subject", "condition": "contains", "value": "x"}
    assert and_criteria([a]) == [a]
    assert and_criteria([a, b, c]) == [
        a,
        {**b, "logical_operator": "AND"},
        {**c, "logical_operator": "AND"},
    ]


def test_date_uses_instance_timezone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SDP_TIMEZONE", "America/New_York")
    # 2026-12-01 00:00 EST == 05:00 UTC
    assert date_to_epoch_ms("2026-12-01") == "1796101200000"
    # 2027-11-30 23:59:59 EST == 2027-12-01 04:59:59 UTC
    assert date_to_epoch_ms("2027-11-30", end_of_day=True) == "1827637199000"


def test_date_defaults_to_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SDP_TIMEZONE", "UTC")
    assert date_to_epoch_ms("2026-12-01") == "1796083200000"


def test_date_passthrough_and_explicit_offset() -> None:
    assert date_to_epoch_ms("1796101200000") == "1796101200000"
    assert date_to_epoch_ms("2026-12-01T00:00:00+00:00", end_of_day=True) == "1796083200000"


async def test_technician_ref_id_and_name_need_no_lookup() -> None:
    assert await technician_ref("17702") == {"id": "17702"}
    assert await technician_ref(" Jane Smith ") == {"name": "Jane Smith"}


@respx.mock
async def test_technician_ref_resolves_email() -> None:
    route = respx.get(f"{BASE}/technicians").mock(
        return_value=httpx.Response(200, json={
            "technicians": [{"id": "10", "email_id": "jsmith@example.com"}]
        })
    )
    assert await technician_ref("jsmith@example.com") == {"id": "10"}
    assert route.called
