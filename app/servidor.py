"""Sobe a API: uv run uvicorn app.servidor:criar_app --factory

Aqui as peças de verdade se encontram: a configuração, os logs, o banco e a API.
"""

from fastapi import FastAPI

from app.api import criar_api
from app.banco import abrir_banco
from app.config import Configuracao
from app.logs import configurar_logs


def criar_app() -> FastAPI:
    """Monta a API com a configuração do ambiente. O uvicorn a chama ao subir."""
    configurar_logs()
    config = Configuracao()
    sessoes = abrir_banco(config.database_url)
    return criar_api(sessoes)
