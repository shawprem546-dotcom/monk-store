from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    bot_token: str = "test:token"
    bot_mode: Literal["test", "production"] = "test"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/monk"
    redis_url: str = "redis://localhost:6379/0"
    admin_ids: set[int] = Field(default_factory=set)
    encryption_key: str = ""
    support_url: str = "https://t.me/monk_store_support"
    store_name: str = "MONK STORE"
    store_tagline: str = "Premium • Secure • Fast • Reliable"
    usdt_enabled: bool = True
    ltc_enabled: bool = True
    binance_enabled: bool = False
    usdt_bep20_address: str = Field(
        default="", validation_alias=AliasChoices("usdt_bep20_address", "BSC_WALLET_ADDRESS")
    )
    usdt_bep20_contract: str = Field(
        default="0x55d398326f99059fF775485246999027B3197955",
        validation_alias=AliasChoices("usdt_bep20_contract", "USDT_CONTRACT_ADDRESS"),
    )
    bsc_chain_id: int = 56
    bsc_rpc_url: str = ""
    bsc_confirmations: int = 12
    usdt_decimals: int = 18
    ltc_address: str = ""
    ltc_api_url: str = "https://api.blockcypher.com/v1/ltc/main"
    ltc_api_token: str = ""
    ltc_confirmations: int = 3
    ltc_usd_rate: Decimal = Decimal("100")
    binance_id: str = ""
    reservation_minutes: int = 20
    referral_reward_percent: int = 5
    log_level: str = "INFO"
    health_port: int = Field(
        default=8080,
        validation_alias=AliasChoices("health_port", "HEALTH_PORT", "PORT"),
    )
    worker_poll_seconds: int = 20
    payment_poll_seconds: int = 20
    quote_expiry_minutes: int = 15
    low_stock_alert_minutes: int = 60
    base_dir: Path = Path(__file__).resolve().parents[1]

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        return (
            value.replace("postgres://", "postgresql+asyncpg://", 1).replace(
                "postgresql://", "postgresql+asyncpg://", 1
            )
            if "+asyncpg" not in value
            else value
        )

    @field_validator("admin_ids", mode="before")
    @classmethod
    def parse_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return {int(part.strip()) for part in value.split(",") if part.strip()}
        return value

    @field_validator(
        "bsc_confirmations",
        "ltc_confirmations",
        "reservation_minutes",
        "payment_poll_seconds",
        "quote_expiry_minutes",
    )
    @classmethod
    def positive_numbers(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be greater than zero")
        return value

    @field_validator("usdt_decimals")
    @classmethod
    def token_decimals(cls, value: int) -> int:
        if not 0 <= value <= 36:
            raise ValueError("must be between 0 and 36")
        return value

    @field_validator("referral_reward_percent")
    @classmethod
    def reward_range(cls, value: int) -> int:
        if not 0 <= value <= 100:
            raise ValueError("must be between 0 and 100")
        return value

    @model_validator(mode="after")
    def production_requirements(self) -> "Settings":
        if self.bot_mode != "production":
            return self
        missing = []
        for name in ("bot_token", "database_url", "redis_url", "encryption_key"):
            if not getattr(self, name) or getattr(self, name) == "test:token":
                missing.append(name.upper())
        if self.usdt_enabled and (not self.bsc_rpc_url or not self.usdt_bep20_address):
            missing.append("BSC_RPC_URL/BSC_WALLET_ADDRESS")
        if self.ltc_enabled and not self.ltc_address:
            missing.append("LTC_ADDRESS")
        if missing:
            raise ValueError(f"production configuration missing: {', '.join(missing)}")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
