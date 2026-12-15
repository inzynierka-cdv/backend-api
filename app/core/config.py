import secrets
from datetime import timedelta
from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "My API"

    allowed_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    database_url: str | None = None
    # loader-api serves the calls (GET /offers); e.g. http://vm-loader:8080 on GCP, http://localhost:8000 locally
    loader_api_url: str | None = None
    loader_api_timeout_seconds: float = 10.0

    # w dev, gdy JWT_SECRET nie jest ustawiony, losujemy klucz przy starcie
    # (tokeny przestaja wtedy dzialac po restarcie, tak samo jak dane w pamieci)
    jwt_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    google_client_id: str = ""
    ceidg_api_token: str = ""
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30

    # Fixed EUR->PLN rate for comparing SEDIA amounts with PLN preferences. Kept in config, not fetched
    # from NBP, so that matching stays deterministic and reproducible.
    eur_pln_rate: float = 4.30

    # Facts the loader's model quoted from a call's regulamin or criteria (confidence 'document') exclude a call only
    # when this is on. Switch it on once the extraction evaluation passes its gate for document facts
    # (loader-api: python -m scripts.eval_extraction score); until then they warn like any model fact.
    document_facts_hard: bool = False

    # "Podpowiedz z opisu": Gemini on Vertex AI reads the project's description and suggests the form's codes. Off by
    # default because every call is billed; on GCP the VM's service account needs roles/aiplatform.user.
    suggest_enabled: bool = False
    vertex_project_id: str = ""
    vertex_region: str = "global"
    llm_model: str = "gemini-3.8-flash"

    cookie_name: str = "access_token"
    cookie_secure: bool = False  # na produkcji (HTTPS) ustaw True

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @property
    def access_token_ttl(self) -> timedelta:
        return timedelta(minutes=self.access_token_ttl_minutes)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

