"""Configuração lida de variáveis de ambiente (ou de um arquivo .env)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict


def _project_root() -> Path:
    """Pasta do projeto (onde fica data/). Instalado como pacote comum, vale FOGO_PERTO_ROOT
    ou a pasta de onde o programa foi chamado."""
    env = os.environ.get("FOGO_PERTO_ROOT")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve().parents[2]
    if (here / "data").is_dir():
        return here
    return Path.cwd().resolve()


PROJECT_ROOT = _project_root()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8-sig", extra="ignore"
    )

    orientacao_file: Path = PROJECT_ROOT / "data" / "orientacao.yaml"
    textos_eval_file: Path = PROJECT_ROOT / "eval" / "textos.yaml"
    cache_dir: Path = PROJECT_ROOT / ".cache"

    # LLM no formato provedor:modelo do init_chat_model, por exemplo
    # "google_genai:gemini-3.5-flash-lite". Vazio = só o texto fixo, sem modelo nem chave.
    llm_model: str | None = None
    llm_temperature: float = 0.2
    llm_timeout_s: float = 30.0
    llm_retry_waits: str = "5,15,30"

    # Chave gratuita do FIRMS (NASA), pedida com um e-mail em firms.modaps.eosdis.nasa.gov/api.
    # Sem ela, o programa usa só os arquivos do INPE, que não pedem chave.
    firms_map_key: str | None = None

    # Regras do alerta
    raio_km: int = 10
    perto_km: int = 5
    janela_h: int = 24

    # Demo pública
    demo_daily_limit: int = 150
    demo_session_limit: int = 15
    demo_per_minute_limit: int = 8
    demo_timezone: str = "America/Belem"
    demo_state_dir: Path = Path("/tmp/fogo-perto-demo")

    @property
    def retry_waits(self) -> tuple[float, ...]:
        return tuple(float(x) for x in self.llm_retry_waits.split(",") if x.strip())


@lru_cache
def get_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env", override=False, encoding="utf-8-sig")
    return Settings()
