"""Sobe a API: uv run uvicorn app.servidor:criar_app --factory

Aqui as peças de verdade se encontram: a configuração, os logs, o banco, o robô
na plataforma e a API.
"""

from fastapi import FastAPI

from app.api import criar_api
from app.banco import abrir_banco
from app.config import Configuracao
from app.logs import configurar_logs
from app.plataforma import rodar_na_plataforma


def criar_app() -> FastAPI:
    """Monta a API com a configuração do ambiente. O uvicorn a chama ao subir."""
    configurar_logs()
    config = Configuracao()
    sessoes = abrir_banco(config.database_url)

    def rodar(id_execucao: int) -> None:
        rodar_na_plataforma(config, sessoes, id_execucao)

    return criar_api(sessoes, rodar)
