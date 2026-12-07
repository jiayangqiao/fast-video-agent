"""Explicit configuration; no implicit connection to company infrastructure."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FVA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_assignment=True,
    )

    mode: Literal["demo", "real"] = "demo"
    environment: str = "local"
    host: str = "127.0.0.1"
    port: int = Field(default=8015, ge=1, le=65535)
    database_url: str = "sqlite+aiosqlite:///.runtime/agent.sqlite3"
    runtime_dir: Path = Path(".runtime")
    api_prefix: str = "/magic-video-agent"
    service_token: SecretStr = SecretStr("")
    worker_enabled: bool = True
    poll_interval_seconds: float = Field(default=0.25, gt=0)
    task_timeout_seconds: float = Field(default=3600, gt=0)
    max_poll_errors: int = Field(default=5, ge=1)
    max_iterations: int = Field(default=64, ge=1)
    max_retries: int = Field(default=2, ge=0)
    lease_ttl_seconds: float = Field(default=30, ge=3)
    event_history_limit: int = Field(default=1000, ge=1)
    sse_heartbeat_seconds: float = Field(default=15, gt=0)
    agent_version: Literal["V1", "V2", "V3"] = "V2"
    agent_version_weights: dict[str, float] = Field(default_factory=dict)
    model_base_url: str = ""
    model_api_key: SecretStr = SecretStr("")
    model_name: str = ""
    model_timeout_seconds: float = Field(default=120, gt=0)
    gateway_base_url: str = ""
    gateway_token: SecretStr = SecretStr("")
    gateway_token_header: str = "Authorization"
    gateway_timeout_seconds: float = Field(default=30, gt=0)
    tool_config: dict = Field(default_factory=dict)
    gradio_enabled: bool = False

    @model_validator(mode="after")
    def validate_real_configuration(self):
        if self.mode == "real":
            missing = [
                name
                for name in ("model_base_url", "model_name", "gateway_base_url")
                if not getattr(self, name).strip()
            ]
            if missing:
                raise ValueError(
                    "real 模式缺少配置: " + ", ".join(f"FVA_{n.upper()}" for n in missing)
                )
        if not self.api_prefix.startswith("/"):
            raise ValueError("api_prefix 必须以 / 开头")
        return self
