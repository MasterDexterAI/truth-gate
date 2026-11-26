"""Settings loaded from the environment / .env (see .env.example).

Secrets and model names come only from here. Never hardcode them elsewhere.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

Strategy = Literal["fixed", "sliding", "parent_child"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql://truthgate:truthgate@localhost:5433/truthgate"
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None

    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    llm_model: str = Field(..., description='e.g. "openai/<model>" or "anthropic/<model>"')
    reranker_model: str = "BAAI/bge-reranker-v2-m3"

    chunk_strategy: Strategy = "parent_child"
    hybrid_top_k: int = 50
    rrf_k: int = 60
    rerank_top_n: int = 5
    rerank_min_score: float = 0.2  # placeholder, calibrate on the eval set
    llm_max_retries: int = Field(2, ge=0, le=2)  # CLAUDE.md rule 8: never above 2


@lru_cache
def get_settings() -> Settings:
    return Settings()
