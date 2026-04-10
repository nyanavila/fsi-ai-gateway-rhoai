from typing import Optional
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── Anthropic — escalation tier only ─────────────────────────────────────
    ANTHROPIC_API_KEY: str
    MODEL_SMALL:  str = "claude-haiku-4-5-20251001"
    MODEL_MEDIUM: str = "claude-sonnet-4-6"
    MODEL_LARGE:  str = "claude-opus-4-6"

    # ── RHOAI KServe in-cluster Granite ───────────────────────────────────────
    # All routes except CX_ESCALATE use this endpoint
    # API key is "EMPTY" — no auth needed for in-cluster KServe
    MAAS_API_KEY:           str = "EMPTY"
    MAAS_ENDPOINT:          str = "http://granite-3-1-8b-instruct-predictor.ic-shared-llm.svc.cluster.local:8080/v1"
    MAAS_MODEL_CLASSIFIER:  str = "granite-3-1-8b-instruct"
    MAAS_MODEL_SIMPLE:      str = "granite-3-1-8b-instruct"
    MAAS_MODEL_COMPLEX:     str = "granite-3-1-8b-instruct"
    MAAS_MODEL_REASONING:   str = "granite-3-1-8b-instruct"
    MAAS_MODEL_SAFETY:      str = "granite-3-1-8b-instruct"

    # ── Redis HA (Sentinel) ───────────────────────────────────────────────────
    REDIS_URL:               str  = "redis://redis-primary:6379/0"
    REDIS_SENTINEL_ENABLED:  bool = True
    REDIS_SENTINEL_HOSTS:    str  = "redis-sentinel:26379"
    REDIS_SENTINEL_MASTER:   str  = "mymaster"
    REDIS_SENTINEL_PASSWORD: str  = "fsi-gateway-redis-secret-change-in-prod"

    # ── CORS ──────────────────────────────────────────────────────────────────
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:5173"

    # ── Token budgets (daily, per department) ─────────────────────────────────
    BUDGET_CX_DAILY_TOKENS:      int = 5_000_000
    BUDGET_IT_DAILY_TOKENS:      int = 1_000_000
    BUDGET_FINANCE_DAILY_TOKENS: int = 500_000
    BUDGET_DEFAULT_DAILY_TOKENS: int = 500_000

    # ── App ───────────────────────────────────────────────────────────────────
    LOG_LEVEL: str = "INFO"
    APP_ENV:   str = "production"

    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()
