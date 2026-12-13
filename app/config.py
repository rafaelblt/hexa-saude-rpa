"""Configuração do robô, lida das variáveis de ambiente e do arquivo .env."""

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Configuracao(BaseSettings):
    """O que muda de um ambiente para outro. O protocolo nunca vai para o código."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    url_plataforma: str
    protocolo: str
    headless: bool = True
    espera_segundos: float = Field(default=10, gt=0)  # por um elemento ou pela API da fila
    tentativas: int = Field(default=3, ge=1)  # por paciente, só nas falhas passageiras
    intervalo_minutos: int = Field(default=30, ge=1)  # entre as execuções agendadas
    pasta_evidencias: Path = Path("evidencias")
    pasta_logs: Path = Path("logs")
    database_url: str = "sqlite:///hexa-saude.db"
    chrome_bin: str | None = None
    chromedriver: str | None = None

    @field_validator("url_plataforma")
    @classmethod
    def _sem_barra_no_fim(cls, url: str) -> str:
        return url.rstrip("/")
