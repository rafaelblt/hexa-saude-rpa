"""O job que roda o robô ao subir a API e depois de tempos em tempos, por padrão
a cada 30 minutos, com Origem AGENDADA.

O BackgroundScheduler do APScheduler tem a sua própria thread e roda cada job numa
thread do seu pool: o robô, que é síncrono, não trava a API. O agendador sobe e
para junto com a API, no app/servidor.py.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session, sessionmaker

from app.banco import OrigemExecucao
from app.execucao import ExecucaoEmAndamento, iniciar_execucao
from app.logs import evento

log = logging.getLogger(__name__)

ID_DO_JOB = "execucao-agendada"


def criar_agendador(
    sessoes: sessionmaker[Session], rodar: Callable[[int], object], intervalo_minutos: int
) -> BackgroundScheduler:
    """O agendador, ainda parado, com o job: a primeira execução agendada vem
    assim que ele liga, ao subir a API, e as seguintes a cada intervalo."""
    agendador = BackgroundScheduler(timezone=UTC)
    agendador.add_job(
        executar_agendada,
        "interval",
        minutes=intervalo_minutos,
        args=[sessoes, rodar],
        id=ID_DO_JOB,
        name="execução agendada do robô",
        next_run_time=datetime.now(UTC),
        # Quando o agendador liga, esse horário já passou, porque a API ainda
        # estava subindo. Por padrão, o APScheduler pula a execução que atrasou
        # mais de 1 s; sem limite, a atrasada roda mesmo assim, inclusive depois
        # de a máquina dormir.
        misfire_grace_time=None,
        # Se uma execução passar do intervalo, a próxima não começa por cima dela,
        # e as que atrasaram viram uma só.
        max_instances=1,
        coalesce=True,
    )
    return agendador


def executar_agendada(sessoes: sessionmaker[Session], rodar: Callable[[int], object]) -> None:
    """Uma execução com Origem AGENDADA. Se já houver uma em andamento, esta é
    ignorada, com um aviso no log, e a próxima vem no horário de sempre."""
    try:
        id_execucao = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)
    except ExecucaoEmAndamento as erro:
        # O aviso não é de nenhuma execução, então só aparece no console, que não
        # mostra os dados do evento: o ID da que está rodando vai também no texto.
        log.warning(
            "execução agendada ignorada: %s (IDExecucaoEmAndamento=%s)",
            erro,
            erro.id_em_andamento,
            extra=evento("ExecucaoAgendadaIgnorada", IDExecucaoEmAndamento=erro.id_em_andamento),
        )
        return
    rodar(id_execucao)


def proxima_execucao(agendador: BackgroundScheduler) -> datetime | None:
    """Quando o job roda de novo; None com o agendador parado."""
    if not agendador.running:
        return None
    return agendador.get_job(ID_DO_JOB).next_run_time
