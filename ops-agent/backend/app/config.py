from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # Supabase
    supabase_url: str = ""
    supabase_key: str = ""

    # Subconscious — OpenAI-compatible LLM gateway (replaces Lava)
    subconscious_api_key: str = ""
    subconscious_base_url: str = "https://api.subconscious.dev/v1"
    subconscious_model: str = "subconscious/tim-qwen3.6-27b"

    # Legacy Lava vars retained for safety; unused in the Subconscious path
    lava_api_key: str = ""
    lava_base_url: str = "https://api.lava.dev/v1"

    # Natoma MCP gateway — replaces mocked tools
    natoma_mcp_github_url: str = ""
    natoma_mcp_github_key: str = ""
    natoma_mcp_linear_url: str = ""
    natoma_mcp_linear_key: str = ""
    natoma_mcp_slack_url: str = ""
    natoma_mcp_slack_key: str = ""

    # Hex memory layer — falls back to mock if empty
    hex_api_token: str = ""
    hex_project_id: str = ""
    hex_base_url: str = "https://app.hex.tech/api/v1"

    environment: str = "development"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
