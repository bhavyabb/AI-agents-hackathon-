"""Integration tests for the Subconscious LLM swap and MCP scaffolding.

Run from ops-agent/backend/ with:
    .venv/bin/python -m pytest tests/ -v

Tests are real-network where credentials are available; tests that need
credentials we don't have are skipped automatically.
"""
import asyncio
import os
import json
import pytest

from app.config import settings
from app.utils.lava_client import lava_client, _strip_json_fence, _to_openai_tools
from app.utils.tool_executor import (
    _get_recent_deployments,
    _normalize_github_commits,
    _MOCK_DEPLOYMENTS_FALLBACK,
)
from app.natoma_mcp import NatomaMCP, NatomaUnavailable, extract_text, extract_json
from app.natoma_actions import create_linear_ticket, post_slack_message


# ─── Pure unit tests (no network) ─────────────────────────────────


def test_strip_json_fence_plain():
    assert _strip_json_fence('{"x": 1}') == '{"x": 1}'


def test_strip_json_fence_fenced():
    raw = "```json\n{\"x\": 1}\n```"
    assert _strip_json_fence(raw) == '{"x": 1}'


def test_strip_json_fence_no_lang_tag():
    raw = "```\n{\"x\": 1}\n```"
    assert _strip_json_fence(raw) == '{"x": 1}'


def test_to_openai_tools_shape():
    out = _to_openai_tools([{
        "name": "x",
        "description": "y",
        "input_schema": {"type": "object", "properties": {}},
    }])
    assert out[0]["type"] == "function"
    assert out[0]["function"]["name"] == "x"
    assert out[0]["function"]["parameters"] == {"type": "object", "properties": {}}


def test_extract_text_handles_empty():
    assert extract_text({}) == ""
    assert extract_text({"content": []}) == ""
    assert extract_text({"content": [{"type": "text", "text": "hi"}]}) == "hi"


def test_extract_json_returns_parsed_or_raw():
    assert extract_json({"content": [{"type": "text", "text": '{"a": 1}'}]}) == {"a": 1}
    assert extract_json({"content": [{"type": "text", "text": "not json"}]}) == "not json"
    assert extract_json({"content": []}) is None


def test_natoma_mcp_unconfigured_marker():
    m = NatomaMCP(url="", key="", name="empty")
    assert m.configured is False


def test_mock_deployments_contract():
    """The mock-path return value MUST match the contract documented in
    tool_executor.py. If this shape changes, the Root Cause agent prompt
    breaks silently."""
    out = _MOCK_DEPLOYMENTS_FALLBACK("svc", 5)
    assert set(out.keys()) == {"service", "deployments"}
    assert out["service"] == "svc"
    assert len(out["deployments"]) > 0
    d = out["deployments"][0]
    for key in ("version", "deployed_at", "deployed_by", "commit", "changes"):
        assert key in d, f"missing {key} in mock deployment record"
    assert isinstance(d["changes"], list)


def test_normalize_github_commits_list_form():
    payload = [
        {
            "sha": "abc1234567",
            "commit": {
                "message": "fix: pool exhaustion\n\nLonger body",
                "author": {"name": "Alice", "date": "2026-05-13T10:00:00Z"},
            },
        },
    ]
    out = _normalize_github_commits(payload, 5)
    assert len(out) == 1
    assert out[0]["version"] == "abc1234"
    assert out[0]["deployed_by"] == "Alice"
    assert out[0]["changes"] == ["fix: pool exhaustion"]


def test_normalize_github_commits_items_wrapped():
    payload = {"items": [{"sha": "deadbeef", "commit": {"message": "x", "author": {"name": "Bob"}}}]}
    out = _normalize_github_commits(payload, 5)
    assert out[0]["version"] == "deadbee"


def test_normalize_github_commits_empty():
    assert _normalize_github_commits(None, 5) == []
    assert _normalize_github_commits({}, 5) == []
    assert _normalize_github_commits([], 5) == []


# ─── Live Subconscious tests ──────────────────────────────────────


pytestmark_subconscious = pytest.mark.skipif(
    not settings.subconscious_api_key,
    reason="SUBCONSCIOUS_API_KEY not set",
)


@pytestmark_subconscious
@pytest.mark.asyncio
async def test_subconscious_chat_returns_text():
    resp = await lava_client.chat(
        "You are a one-word echo.",
        [{"role": "user", "content": "Say hello in exactly one word."}],
        max_tokens=20,
    )
    text = lava_client._extract_text(resp)
    assert isinstance(text, str)
    assert len(text) > 0


@pytestmark_subconscious
@pytest.mark.asyncio
async def test_subconscious_chat_json_parses():
    parsed = await lava_client.chat_json(
        'Reply with {"ok": true}',
        [{"role": "user", "content": "ping"}],
        max_tokens=60,
    )
    assert isinstance(parsed, dict)
    assert parsed.get("ok") is True


# ─── Tool-executor fallback ───────────────────────────────────────


@pytest.mark.asyncio
async def test_get_recent_deployments_falls_back_when_unconfigured():
    """With no GitHub MCP credentials, we MUST still return mock data."""
    # The settings object was created at import time; if creds aren't set,
    # the global _github_mcp.configured will be False and we hit the mock.
    if settings.natoma_mcp_github_url and settings.natoma_mcp_github_key:
        pytest.skip("GitHub MCP is configured — fallback path not exercised here")

    out = await _get_recent_deployments({"service": "payment-service", "limit": 2})
    assert out["service"] == "payment-service"
    assert len(out["deployments"]) <= 2
    assert out["deployments"][0]["deployed_by"]  # non-empty


# ─── Natoma side-effect fallbacks ────────────────────────────────


@pytest.mark.asyncio
async def test_linear_create_skipped_when_unconfigured():
    if settings.natoma_mcp_linear_url and settings.natoma_mcp_linear_key:
        pytest.skip("Linear MCP is configured")
    out = await create_linear_ticket(
        incident_id="INC-TEST",
        title="test",
        description="test",
    )
    assert out["skipped"] is True
    assert "not set" in out["reason"]


@pytest.mark.asyncio
async def test_slack_post_skipped_when_unconfigured():
    if settings.natoma_mcp_slack_url and settings.natoma_mcp_slack_key:
        pytest.skip("Slack MCP is configured")
    out = await post_slack_message("hello")
    assert out["skipped"] is True


@pytest.mark.asyncio
async def test_linear_real_if_configured():
    if not (settings.natoma_mcp_linear_url and settings.natoma_mcp_linear_key):
        pytest.skip("Linear MCP not configured")
    out = await create_linear_ticket(
        incident_id="INC-TEST",
        title="HiveOps test ticket — safe to delete",
        description="Created by tests/test_subconscious_swap.py",
    )
    assert out["skipped"] is False
    assert out.get("ticket_url") or out.get("ticket_id") or out.get("raw_text")


@pytest.mark.asyncio
async def test_slack_real_if_configured():
    if not (settings.natoma_mcp_slack_url and settings.natoma_mcp_slack_key):
        pytest.skip("Slack MCP not configured")
    out = await post_slack_message(
        text=":wave: HiveOps test message from pytest — safe to ignore",
    )
    assert out["skipped"] is False


@pytest.mark.asyncio
async def test_get_recent_deployments_real_github_if_configured():
    if not (settings.natoma_mcp_github_url and settings.natoma_mcp_github_key):
        pytest.skip("GitHub MCP not configured")
    out = await _get_recent_deployments({"service": "payment-service", "limit": 3})
    assert out["service"] == "payment-service"
    assert len(out["deployments"]) > 0
    d = out["deployments"][0]
    # Real GitHub commits have non-mock authors and proper sha
    assert d["deployed_by"] != "ci-bot", "looks like the mock leaked through"
