"""Sobe a API: uv run uvicorn app.servidor:criar_app --factory

Aqui as peças de verdade se encontram: a configuração, os logs, o banco, o robô
na plataforma, o agendador e a API.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy.orm import Session, sessionmaker

from app.agendador import criar_agendador, proxima_execucao
from app.api import criar_api
from app.banco import abrir_banco
from app.config import Configuracao
from app.execucao import encerrar_execucao_presa, execucao_em_andamento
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
        encerrar_execucao_interrompida(sessoes, config.pasta_logs)
        agendador.start()
        yield
        # Espera a execução agendada que estiver rodando, para ela registrar o fim.
        agendador.shutdown(wait=True)

    return criar_api(sessoes, rodar, lambda: proxima_execucao(agendador), ciclo_de_vida)


def encerrar_execucao_interrompida(sessoes: sessionmaker[Session], pasta_logs: Path) -> None:
    """Ao subir, nenhum robô desta API está rodando, e o enunciado não permite duas
    execuções ao mesmo tempo. Uma execução EM_ANDAMENTO é, então, de um processo
    que parou sem registrar o fim (docker stop, kill, queda de energia), e
    recusaria todas as próximas: ela é encerrada com FALHA."""
    presa = execucao_em_andamento(sessoes)
    if presa is not None:
        encerrar_execucao_presa(
            sessoes, presa.IDExecucao, "interrompida: a API parou antes do fim", pasta_logs
        )
