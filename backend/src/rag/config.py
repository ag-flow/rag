from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import (
    AnyHttpUrl,
    Field,
    PostgresDsn,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration applicative — lue depuis le .env + env vars.

    Depuis M5c, les coffres Harpocrate sont configurables exclusivement
    via l'IHM /ui/settings/harpocrate-vaults (table harpocrate_vaults).
    Aucune variable d'env HARPOCRATE_API_TOKEN_* / HARPOCRATE_API_URL_*
    n'est lue au boot.
    """

    database_url: PostgresDsn
    rag_postgres_admin_url: PostgresDsn
    rag_master_key: SecretStr
    rag_public_url: AnyHttpUrl

    environment: Literal["dev", "staging", "prod"] = "dev"
    log_level: str = "INFO"
    sync_worker_poll_interval_seconds: int = Field(default=30, ge=1)

    # Interval par défaut entre 2 syncs d'une même source (override possible
    # par source via config.sync_interval_seconds). 5 min = bon compromis
    # entre fraicheur et coût bande passante GitHub.
    sync_default_interval_seconds: int = Field(default=300, ge=60)

    # Racine des clones git locaux. En prod : volume Docker named `rag_repos`
    # monté sur /var/lib/rag/repos. En test : `tmp_path` via fixture pytest.
    sync_repos_root: Path = Path("/var/lib/rag/repos")

    pricing_file: Path = Field(
        default=Path("/app/config/pricing.yml"),
        description="Chemin du fichier YAML de tarifs providers d'embedding.",
    )

    harpocrate_dek: SecretStr | None = Field(
        default=None,
        description="Passphrase pgcrypto pour chiffrer les api_keys en DB. "
        "Min 32 chars. Requis dès qu'un coffre est créé.",
    )

    harpocrate_connect_client_id: str = Field(
        default="ragflow",
        pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$",
        description="client_id de ragflow dans le registre « Applications connectées » "
        "de l'instance Harpocrate (parcours « Connecter à Harpocrate »). Paramétrable : "
        "la déclaration est propre à chaque instance Harpocrate.",
    )

    rag_mcp_resource: str | None = Field(
        default=None,
        pattern=r"^https?://[^\s\"]+$",
        description="Identifiant de ressource de la surface MCP : l'audience (`aud`) "
        "exigée des jetons de l'IdP et le `resource` des métadonnées RFC 9728. "
        "Vide = `<url publique>/mcp`. Valeur de configuration, jamais dérivée de "
        "l'IdP : c'est le mapper d'audience côté IdP qui doit la reproduire.",
    )

    rag_local_session_ttl_seconds: int = Field(default=28800, ge=60)

    rag_admin_env_file: Path = Field(
        default=Path("/app/data/admin.env"),
        description="Fichier .env dédié aux réglages d'auth pilotés par l'IHM "
        "(RAG_OIDC_CLIENT_SECRET, RAG_LOCAL_AUTH_DISABLED). Inscriptible par le "
        "backend, relu à chaud, éditable à la main pour le break-glass. Distinct "
        "du .env principal qui, lui, porte les secrets critiques.",
    )

    rag_upload_max_mb: int = Field(
        default=25,
        ge=1,
        le=200,
        description="Taille maximale d'un fichier déposé (docx, pptx, pdf, image), en Mo. "
        "Le fichier est tenu en mémoire à l'acceptation puis au traitement.",
    )
    rag_extraction_timeout_seconds: int = Field(
        default=120, ge=5, le=3600, description="Durée maximale d'extraction d'un fichier."
    )
    rag_extraction_memory_mb: int = Field(
        default=1024,
        ge=256,
        description="Mémoire maximale d'un processus d'extraction, en Mo (un par job).",
    )

    rag_load_gate_proc_root: Path = Field(
        default=Path("/proc"),
        description="Racine /proc de la MACHINE lue par le gate de charge "
        "(meminfo, PSI). En conteneur, monter le /proc de l'hôte (ex. "
        "/proc:/host/proc:ro) et pointer ici : le procfs propre au conteneur "
        "décrit le nœud Proxmox entier sur une machine LXC.",
    )

    rag_session_secret: SecretStr = SecretStr("")

    rag_webhook_secret: SecretStr | None = Field(
        default=None,
        description="Secret HMAC pour signer les payloads webhook (X-RAG-Signature). "
        "Optionnel — si absent, la signature est omise (warning au dispatch).",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("rag_master_key")
    @classmethod
    def master_key_non_empty(cls, v: SecretStr) -> SecretStr:
        if not v.get_secret_value().strip():
            raise ValueError("RAG_MASTER_KEY must not be empty")
        return v

    @field_validator("harpocrate_dek")
    @classmethod
    def _validate_harpocrate_dek_length(cls, v: SecretStr | None) -> SecretStr | None:
        if v is None:
            return None
        raw = v.get_secret_value()
        # Une valeur vide (HARPOCRATE_DEK= dans .env) est traitée comme absente —
        # le DEK est optionnel tant qu'aucun coffre n'est créé en DB.
        if raw == "":
            return None
        if len(raw) < 32:
            raise ValueError("HARPOCRATE_DEK doit faire au moins 32 caractères")
        return v

    @model_validator(mode="after")
    def fill_session_secret_fallback(self) -> Settings:
        """`RAG_SESSION_SECRET` (32+ chars) signe les cookies `_oidc_session`.

        Fallback dev : si absent, utilise `RAG_MASTER_KEY` (qui doit alors
        etre lui-meme >= 32 chars). En prod, fournir explicitement
        `RAG_SESSION_SECRET=<openssl rand -hex 32>`.
        """
        if not self.rag_session_secret.get_secret_value():
            self.rag_session_secret = self.rag_master_key
        if len(self.rag_session_secret.get_secret_value()) < 32:
            raise ValueError(
                "RAG_SESSION_SECRET must be >= 32 chars "
                "(use `openssl rand -hex 32` to generate one)"
            )
        return self
