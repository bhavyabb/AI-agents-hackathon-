"""Side-effect actions backed by Natoma MCPs.

create_linear_ticket  → Linear's `save_issue` MCP tool (verified live).
post_slack_message    → Slack's `lookup_channel` → `post_message` (verified live).

Both helpers return a result dict the pipeline can stash on the dossier.
When the relevant MCP is not configured, they return a {"skipped": True,
"reason": ...} sentinel so the pipeline keeps running on a fresh clone.
"""
from typing import Any, Optional

from app.config import settings
from app.natoma_mcp import NatomaMCP, NatomaUnavailable, NatomaMCPError, extract_json, extract_text
from app.utils.logger import get_logger

logger = get_logger("natoma_actions")

# Default channel; Slack auto-prefixes with "all-" when channels are created
# from the modern Slack UI, so we look up by the literal name the workspace has.
SLACK_DEMO_CHANNEL = "all-hiveops"

# Cached lookups to avoid round-tripping list_teams / lookup_channel on every
# pipeline run. The values rarely change during a demo, so this is safe.
_cached_linear_team_id: Optional[str] = None
_cached_slack_channel_id: Optional[str] = None

_linear = NatomaMCP(
    url=settings.natoma_mcp_linear_url,
    key=settings.natoma_mcp_linear_key,
    name="linear",
)

_slack = NatomaMCP(
    url=settings.natoma_mcp_slack_url,
    key=settings.natoma_mcp_slack_key,
    name="slack",
)


def _result_skipped(reason: str) -> dict:
    return {"skipped": True, "reason": reason}


# ─── Linear ───────────────────────────────────────────────────────


async def _linear_team_id() -> Optional[str]:
    """Resolve and cache the first Linear team's UUID."""
    global _cached_linear_team_id
    if _cached_linear_team_id:
        return _cached_linear_team_id

    try:
        result = await _linear.call_tool("list_teams", {})
    except Exception as e:
        logger.warning(f"linear list_teams failed: {e}")
        return None

    payload = extract_json(result) or {}
    teams = payload.get("teams") if isinstance(payload, dict) else payload
    if not teams:
        return None
    first = teams[0] if isinstance(teams, list) else teams
    tid = first.get("id") or first.get("teamId")
    if tid:
        _cached_linear_team_id = tid
        logger.info(f"linear team resolved: {first.get('name','?')} ({tid})")
    return tid


async def create_linear_ticket(
    incident_id: str,
    title: str,
    description: str,
) -> dict:
    """Create a Linear ticket via Natoma MCP's `save_issue` tool."""
    if not _linear.configured:
        return _result_skipped("NATOMA_MCP_LINEAR_URL/KEY not set")

    team_id = await _linear_team_id()
    if not team_id:
        return _result_skipped("no Linear team available")

    args = {
        "title":       title,
        "description": description,
        "team":        team_id,
    }

    try:
        raw = await _linear.call_tool("save_issue", args)
    except (NatomaUnavailable, NatomaMCPError) as e:
        logger.warning(f"linear save_issue failed: {e}")
        return _result_skipped(f"save_issue error: {e}")
    except Exception as e:
        logger.warning(f"linear save_issue error: {e}")
        return _result_skipped(f"save_issue error: {e}")

    parsed = extract_json(raw)
    issue = (
        (parsed.get("issue") if isinstance(parsed, dict) else None)
        or (parsed if isinstance(parsed, dict) else {})
    )
    url = issue.get("url") or issue.get("issueUrl") or issue.get("html_url")
    tid = issue.get("identifier") or issue.get("id")

    return {
        "skipped":    False,
        "ticket_url": url,
        "ticket_id":  tid,
        "raw_text":   extract_text(raw),
    }


# ─── Slack ────────────────────────────────────────────────────────


async def _slack_channel_id(channel_name: str) -> Optional[str]:
    """Resolve and cache a Slack channel ID by its handle."""
    global _cached_slack_channel_id
    if _cached_slack_channel_id:
        return _cached_slack_channel_id

    name = channel_name.lstrip("#")
    try:
        raw = await _slack.call_tool("lookup_channel", {"channel_name": name})
    except Exception as e:
        logger.warning(f"slack lookup_channel failed: {e}")
        return None

    parsed = extract_json(raw) or {}
    # Natoma's Slack MCP returns: {"data": {"channel": {"id": "C0...", ...}}}
    # but older variants returned the channel fields flat. Cover both.
    cid: Optional[str] = None
    if isinstance(parsed, dict):
        data = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
        ch = data.get("channel") if isinstance(data.get("channel"), dict) else data
        cid = ch.get("id") or ch.get("channel_id")

        if not cid:
            # Fall back to scraping a "Channel ID: C0..." line from the message
            msg = parsed.get("message") or ""
            for line in msg.splitlines():
                if "Channel ID:" in line:
                    cid = line.split("Channel ID:")[-1].strip().rstrip("•").strip()
                    break

    if cid:
        _cached_slack_channel_id = cid
        logger.info(f"slack channel resolved: {name} → {cid}")
    return cid


async def post_slack_message(text: str, channel: str = SLACK_DEMO_CHANNEL) -> dict:
    """Post a message to a Slack channel via Natoma MCP."""
    if not _slack.configured:
        return _result_skipped("NATOMA_MCP_SLACK_URL/KEY not set")

    channel_id = await _slack_channel_id(channel)
    if not channel_id:
        return _result_skipped(f"could not resolve Slack channel '{channel}'")

    try:
        raw = await _slack.call_tool("post_message", {
            "channel": channel_id,
            "text":    text,
        })
    except (NatomaUnavailable, NatomaMCPError) as e:
        logger.warning(f"slack post_message failed: {e}")
        return _result_skipped(f"post_message error: {e}")
    except Exception as e:
        logger.warning(f"slack post_message error: {e}")
        return _result_skipped(f"post_message error: {e}")

    parsed = extract_json(raw) or {}
    data = parsed.get("data") if isinstance(parsed, dict) and isinstance(parsed.get("data"), dict) else parsed
    return {
        "skipped":    False,
        "channel":    channel,
        "channel_id": channel_id,
        "message_ts": data.get("ts") if isinstance(data, dict) else None,
        "raw_text":   extract_text(raw),
    }
