"""Tool execution layer.

Most tools are still mocked for the hackathon demo. `get_recent_deployments`
is wired to Natoma's GitHub MCP when NATOMA_MCP_GITHUB_URL/KEY are set in .env;
otherwise it falls back to the mocked shape so the demo still runs offline.
"""
from datetime import datetime, timedelta
from app.config import settings
from app.natoma_mcp import NatomaMCP, NatomaUnavailable, NatomaMCPError, extract_json
from app.utils.logger import get_logger

logger = get_logger("tool_executor")

# Repo queried by the GitHub MCP for "recent deployments" evidence. The repo
# has real commit history so the dossier carries real authors/messages.
GITHUB_DEMO_REPO_OWNER = "aumghelani"
GITHUB_DEMO_REPO_NAME  = "HiveOps-NatomaSub"

_github_mcp = NatomaMCP(
    url=settings.natoma_mcp_github_url,
    key=settings.natoma_mcp_github_key,
    name="github",
)


async def execute_tool(tool_name: str, tool_input: dict) -> dict:
    """Dispatch tool call to mocked implementation."""
    handlers = {
        "search_logs":          _search_logs,
        "get_recent_deployments": _get_recent_deployments,
        "get_service_metrics":  _get_service_metrics,
        "get_config_diff":      _get_config_diff,
        "run_sandbox_command":  _run_sandbox_command,
        "get_hex_stage_context": _get_hex_stage_context,
    }
    handler = handlers.get(tool_name)
    if not handler:
        return {"error": f"Unknown tool: {tool_name}"}

    logger.info(f"tool_call tool={tool_name} input={tool_input}")
    return await handler(tool_input)


async def _search_logs(params: dict) -> dict:
    service = params.get("service", "unknown-service")
    return {
        "service": service,
        "window_minutes": params.get("window_minutes", 30),
        "total_lines_scanned": 48230,
        "matches": [
            f"2026-03-28 14:22:03 ERROR [{service}] ConnectionPoolExhausted: "
            f"max_pool_size=5 active=5 waiting=47",
            f"2026-03-28 14:22:07 ERROR [{service}] Timeout acquiring connection after 5000ms",
            f"2026-03-28 14:22:11 ERROR [{service}] ConnectionPoolExhausted: "
            f"checkout request failed — no available connections",
            f"2026-03-28 14:22:15 WARN  [{service}] Retry 1/3 for checkout transaction",
            f"2026-03-28 14:22:19 ERROR [{service}] All retries exhausted, returning 500",
        ],
        "error_count": 1847,
        "first_seen": "2026-03-28 14:22:03",
    }


# Contract — every code path below must return this shape so the Root Cause
# agent's prompt builder doesn't change:
#   {
#     "service": str,
#     "deployments": [
#       {
#         "version":     str,           # short sha or tag
#         "deployed_at": ISO8601 str,
#         "deployed_by": str,           # author name or login
#         "commit":      str,           # short sha
#         "changes":     [str, ...],    # 1+ bullet-style change descriptions
#       },
#       ...
#     ]
#   }


_MOCK_DEPLOYMENTS_FALLBACK = lambda service, limit: {
    "service": service,
    "deployments": [
        {
            "version": "v2.3.1",
            "deployed_at": (datetime.utcnow() - timedelta(minutes=75)).isoformat(),
            "deployed_by": "ci-bot",
            "commit": "a1b2c3d",
            "changes": ["Updated async checkout handler", "Reduced DB connection pool_size to 5"],
        },
        {
            "version": "v2.3.0",
            "deployed_at": (datetime.utcnow() - timedelta(hours=26)).isoformat(),
            "deployed_by": "ci-bot",
            "commit": "f4e5d6c",
            "changes": ["Performance improvements", "Dependency updates"],
        },
    ][:limit],
}


async def _get_recent_deployments(params: dict) -> dict:
    service = params.get("service", "unknown-service")
    limit   = params.get("limit", 5)

    if not _github_mcp.configured:
        logger.info("get_recent_deployments: github MCP not configured, using mock")
        return _MOCK_DEPLOYMENTS_FALLBACK(service, limit)

    # Try a couple of tool-name candidates — different MCP versions expose
    # commit listing under different names.
    candidates = [
        ("list_commits", {
            "owner":   GITHUB_DEMO_REPO_OWNER,
            "repo":    GITHUB_DEMO_REPO_NAME,
            "perPage": limit,
        }),
        ("search_commits", {
            "q":       f"repo:{GITHUB_DEMO_REPO_OWNER}/{GITHUB_DEMO_REPO_NAME}",
            "perPage": limit,
        }),
    ]
    last_err: Exception | None = None
    for tool_name, args in candidates:
        try:
            raw = await _github_mcp.call_tool(tool_name, args)
            commits = extract_json(raw)
            normalized = _normalize_github_commits(commits, limit)
            if normalized:
                return {"service": service, "deployments": normalized}
        except (NatomaUnavailable, NatomaMCPError) as e:
            last_err = e
            logger.warning(f"github MCP {tool_name} failed: {e}")
        except Exception as e:
            last_err = e
            logger.warning(f"github MCP {tool_name} error: {e}")

    logger.warning(f"github MCP unusable ({last_err}); falling back to mock")
    return _MOCK_DEPLOYMENTS_FALLBACK(service, limit)


def _normalize_github_commits(payload, limit: int) -> list[dict]:
    """Map a GitHub commit list (various MCP response shapes) to the contract."""
    if payload is None:
        return []

    # MCP may return: a bare list, or {"items": [...]}, or {"commits": [...]}
    if isinstance(payload, dict):
        items = payload.get("items") or payload.get("commits") or payload.get("data") or []
    elif isinstance(payload, list):
        items = payload
    else:
        return []

    out = []
    for c in items[:limit]:
        commit = c.get("commit") or {}
        author = commit.get("author") or c.get("author") or {}
        sha = c.get("sha") or c.get("oid") or ""
        message = commit.get("message") or c.get("message") or ""
        first_line = message.splitlines()[0] if message else ""
        deployed_at = (
            author.get("date")
            or commit.get("committer", {}).get("date")
            or datetime.utcnow().isoformat()
        )
        deployed_by = (
            author.get("name")
            or (c.get("author") or {}).get("login")
            or "unknown"
        )
        out.append({
            "version":     sha[:7] if sha else "unknown",
            "deployed_at": deployed_at,
            "deployed_by": deployed_by,
            "commit":      sha[:7] if sha else "",
            "changes":     [first_line] if first_line else ["(no message)"],
        })
    return out


async def _get_service_metrics(params: dict) -> dict:
    service = params.get("service", "unknown-service")
    metric = params.get("metric", "error_rate")
    values = {
        "error_rate":  {"current": 34.2, "baseline": 0.1, "unit": "%"},
        "latency_p95": {"current": 4820, "baseline": 180, "unit": "ms"},
        "cpu":         {"current": 72,   "baseline": 35,  "unit": "%"},
        "memory":      {"current": 68,   "baseline": 60,  "unit": "%"},
    }
    return {"service": service, "metric": metric, **values.get(metric, {})}


async def _get_config_diff(params: dict) -> dict:
    service = params.get("service", "unknown-service")
    return {
        "service": service,
        "changes_found": True,
        "diff": (
            f"--- {service}/config.yaml (v2.3.0)\n"
            f"+++ {service}/config.yaml (v2.3.1)\n"
            f" datasource:\n"
            f"-  pool.max: 20\n"
            f"+  pool.max: 5\n"
            f"-  pool.idle: 10\n"
            f"+  pool.idle: 2\n"
        ),
        "changed_at": (datetime.utcnow() - timedelta(minutes=75)).isoformat(),
        "changed_by": "ci-bot",
    }


async def _run_sandbox_command(params: dict) -> dict:
    action_type = params.get("action_type", "unknown")
    sandbox_results = {
        "config_rollback": {
            "status": "pass",
            "before": {"pool.max": 5, "pool.idle": 2},
            "after": {"pool.max": 20, "pool.idle": 10},
            "diff": "- pool.max: 5\n+ pool.max: 20\n- pool.idle: 2\n+ pool.idle: 10",
            "health_check": "pass",
            "error_rate_after": 0.0,
            "duration_seconds": 12,
        },
        "pod_restart": {
            "status": "pass",
            "pods_restarted": 3,
            "health_check": "pass",
            "duration_seconds": 28,
        },
        "pool_resize": {
            "status": "pass",
            "before": {"pool.max": 5},
            "after": {"pool.max": 20},
            "diff": "- pool.max: 5\n+ pool.max: 20",
            "health_check": "pass",
            "duration_seconds": 8,
        },
    }
    result = sandbox_results.get(action_type, {"status": "pass", "health_check": "pass"})
    return {"action_type": action_type, **result}


async def _get_hex_stage_context(params: dict) -> dict:
    return {
        "stage": params.get("stage", 1),
        "service": params.get("service"),
        "causal_sig": params.get("causal_sig"),
        "note": "Use MemoryLoader directly — this tool is for agent use only",
    }
