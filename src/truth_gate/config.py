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

    # All models run locally and are free: sentence-transformers for embeddings and
    # reranking, Ollama for generation.
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    embedding_query_prefix: str = ""  # bge models expect an instruction prefix on queries
    embedding_batch_size: int = 32
    llm_model: str = Field(..., description='e.g. "ollama/llama3.1:8b"')
    ollama_base_url: str = "http://localhost:11434/v1"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    pdf_strategy: Literal["fast", "hi_res"] = "hi_res"  # hi_res keeps tables as tables
    chunk_strategy: Strategy = "parent_child"
    hybrid_top_k: int = 50
    rrf_k: int = 60
    rerank_top_n: int = 5
    rerank_min_score: float = 0.2  # placeholder, calibrate on the eval set
    llm_max_retries: int = Field(2, ge=0, le=2)  # CLAUDE.md rule 8: never above 2


@lru_cache
def get_settings() -> Settings:
    return Settings()
