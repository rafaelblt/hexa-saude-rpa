"""Sobe a API: uv run uvicorn app.servidor:criar_app --factory

Aqui as peças de verdade se encontram: a configuração, os logs, o banco, o robô
na plataforma, o agendador e a API.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.agendador import criar_agendador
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

    agendador = criar_agendador(sessoes, rodar, config.intervalo_minutos)

    @asynccontextmanager
    async def ciclo_de_vida(api: FastAPI) -> AsyncIterator[None]:
        agendador.start()
        yield
        # Espera a execução agendada que estiver rodando, para ela registrar o fim.
        agendador.shutdown(wait=True)

    return criar_api(sessoes, rodar, ciclo_de_vida)
