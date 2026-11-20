# Copyright (c) 2026 Cadlag. Licensed under Apache 2.0.
"""MT5 Bridge configuration loaded from environment / .env file."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parent / ".env"


class BridgeSettings(BaseSettings):
    """Settings for the MT5 HTTP bridge service."""

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # MT5 terminal connection
    mt5_path: str = r"C:\Program Files\MetaTrader 5\terminal64.exe"
    mt5_login: int = 0
    mt5_password: str = ""
    mt5_server: str = ""
    mt5_timeout: int = 10000
    mt5_portable: bool = False

    # Bridge server
    bridge_host: str = "0.0.0.0"
    bridge_port: int = 18812
    bridge_api_key: str = ""
    bridge_log_level: str = "INFO"

    # Supervisor
    supervisor_port: int = 18813
    supervisor_health_retries: int = 10
    supervisor_health_interval: float = 2.0
    supervisor_shutdown_timeout: int = 10


settings = BridgeSettings()
