"""LLM gateway — routes all agent calls through Subconscious (OpenAI-compatible).

Public surface (chat / chat_json / chat_with_tools / _extract_text) is unchanged
from the original Lava client so callers don't need to be touched. Internally
this now speaks OpenAI's API to https://api.subconscious.dev/v1.

Subconscious auth uses `Authorization: Api-Key <key>` rather than `Bearer <key>`,
which we install via the OpenAI client's default_headers (mirrors the pattern in
natoma-subconscious-starter/python/src/model.py).
"""
import time
import json
from openai import AsyncOpenAI
from tenacity import retry, stop_after_attempt, wait_fixed, retry_if_exception_type
from openai import APIError
from app.config import settings
from app.utils.logger import get_logger

logger = get_logger("lava_client")

# Three named slots kept for backwards-compat with `model_tier` callers.
# Subconscious currently exposes one model; all tiers resolve to the same id.
MODEL_TIERS = {
    "fast":    settings.subconscious_model,
    "default": settings.subconscious_model,
    "strong":  settings.subconscious_model,
}

# Tool definitions are kept in the original Anthropic shape for reference but
# are translated to OpenAI function-tool format on the fly when used.
TOOL_DEFINITIONS = [
    {
        "name": "search_logs",
        "description": "Search service logs for error patterns in a time window",
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {"type": "string"},
                "window_minutes": {"type": "integer", "default": 30},
                "error_pattern": {"type": "string"}
            },
            "required": ["service"]
        }
    },
    {
        "name": "get_recent_deployments",
        "description": "Get recent deployments for a service",
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {"type": "string"},
                "limit": {"type": "integer", "default": 5}
            },
            "required": ["service"]
        }
    },
    {
        "name": "get_service_metrics",
        "description": "Get current error rate and latency metrics",
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {"type": "string"},
                "metric": {"type": "string", "enum": ["error_rate","latency_p95","cpu","memory"]}
            },
            "required": ["service", "metric"]
        }
    },
    {
        "name": "get_config_diff",
        "description": "Get config changes applied to a service in the last N hours",
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {"type": "string"},
                "hours": {"type": "integer", "default": 2}
            },
            "required": ["service"]
        }
    },
    {
        "name": "run_sandbox_command",
        "description": "Run a remediation action in the mocked sandbox environment",
        "input_schema": {
            "type": "object",
            "properties": {
                "action_type": {"type": "string"},
                "params": {"type": "object"}
            },
            "required": ["action_type"]
        }
    },
    {
        "name": "get_hex_stage_context",
        "description": "Query the Hex memory layer for similar past incidents",
        "input_schema": {
            "type": "object",
            "properties": {
                "service": {"type": "string"},
                "causal_sig": {"type": "string"},
                "stage": {"type": "integer", "enum": [1, 2, 3]}
            },
            "required": ["service", "stage"]
        }
    },
]


def _to_openai_tools(tools: list[dict]) -> list[dict]:
    """Translate Anthropic-style tool defs to OpenAI function-tool format."""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("input_schema", {"type": "object"}),
            },
        }
        for t in tools
    ]


class LavaClient:
    """Singleton LLM gateway — Subconscious-backed, OpenAI-shaped under the hood."""

    def __init__(self) -> None:
        self.api_key = settings.subconscious_api_key
        self.base_url = settings.subconscious_base_url
        # Subconscious authenticates with `Api-Key <token>`, not `Bearer <token>`.
        # The OpenAI SDK still needs a non-empty api_key string; our header wins.
        self._client = AsyncOpenAI(
            api_key=self.api_key or "not-used",
            base_url=self.base_url,
            default_headers={"Authorization": f"Api-Key {self.api_key}"},
        )

    @retry(
        stop=stop_after_attempt(2),
        wait=wait_fixed(2),
        retry=retry_if_exception_type(APIError),
    )
    async def chat(
        self,
        system_prompt: str,
        messages: list[dict],
        model_tier: str = "default",
        tools: list[dict] | None = None,
        metadata: dict | None = None,
        max_tokens: int = 2000,
    ) -> dict:
        """Core LLM call. Returns the OpenAI ChatCompletion as a plain dict."""
        model = MODEL_TIERS.get(model_tier, MODEL_TIERS["default"])
        start = time.monotonic()

        oai_messages = [{"role": "system", "content": system_prompt}, *messages]

        kwargs: dict = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": oai_messages,
            # Mirror the starter: disable internal thinking step by default.
            "extra_body": {"chat_template_kwargs": {"enable_thinking": False}},
        }
        if tools:
            kwargs["tools"] = _to_openai_tools(tools)

        resp = await self._client.chat.completions.create(**kwargs)
        result = resp.model_dump()

        latency_ms = int((time.monotonic() - start) * 1000)
        usage = result.get("usage") or {}
        tokens = (usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0)

        logger.info(
            f"subconscious_call model={model} "
            f"agent={metadata.get('agent_name','?') if metadata else '?'} "
            f"tokens={tokens} latency_ms={latency_ms}"
        )
        return result

    async def chat_json(
        self,
        system_prompt: str,
        messages: list[dict],
        model_tier: str = "default",
        metadata: dict | None = None,
        max_tokens: int = 1500,
    ) -> dict:
        """Call the LLM and parse the reply as strict JSON."""
        json_instruction = (
            "\n\nIMPORTANT: Respond with valid JSON only. "
            "No markdown fences, no preamble, no explanation."
        )
        resp = await self.chat(
            system_prompt + json_instruction,
            messages,
            model_tier=model_tier,
            metadata=metadata,
            max_tokens=max_tokens,
        )

        raw = self._extract_text(resp)
        try:
            return json.loads(_strip_json_fence(raw))
        except json.JSONDecodeError:
            logger.warning("JSON parse failed, retrying once")
            resp2 = await self.chat(
                system_prompt + json_instruction,
                messages,
                model_tier=model_tier,
                metadata=metadata,
                max_tokens=max_tokens,
            )
            return json.loads(_strip_json_fence(self._extract_text(resp2)))

    async def chat_with_tools(
        self,
        system_prompt: str,
        messages: list[dict],
        model_tier: str = "default",
        metadata: dict | None = None,
    ) -> tuple[str | None, list[dict]]:
        """Call the LLM with tool definitions. Returns (text, tool_use_blocks).

        Tool-use blocks are reshaped to match the previous Anthropic format
        used by callers: {"type": "tool_use", "id", "name", "input": {...}}.
        """
        resp = await self.chat(
            system_prompt,
            messages,
            model_tier=model_tier,
            tools=TOOL_DEFINITIONS,
            metadata=metadata,
        )
        choice = (resp.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = msg.get("content")

        tool_blocks = []
        for tc in (msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            tool_blocks.append({
                "type":  "tool_use",
                "id":    tc.get("id"),
                "name":  fn.get("name"),
                "input": args,
            })
        return (text, tool_blocks)

    def _extract_text(self, resp: dict) -> str:
        """Pull text content from an OpenAI ChatCompletion dict."""
        choices = resp.get("choices") or []
        if not choices:
            return ""
        msg = choices[0].get("message") or {}
        return (msg.get("content") or "").strip()


def _strip_json_fence(raw: str) -> str:
    """Subconscious occasionally wraps JSON in ```json ... ``` despite instructions."""
    s = raw.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    return s


# Singleton — import lava_client everywhere, never re-instantiate
lava_client = LavaClient()
