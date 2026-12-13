import logging
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.agendador import ID_DO_JOB, criar_agendador, executar_agendada, proxima_execucao
from app.banco import Execucao, OrigemExecucao, StatusExecucao, abrir_banco
from app.execucao import iniciar_execucao


def execucoes(sessoes) -> list[tuple[OrigemExecucao, StatusExecucao]]:
    with sessoes() as sessao:
        return [(e.Origem, e.Status) for e in sessao.scalars(select(Execucao))]


def test_registra_a_execucao_agendada_e_roda_o_robo_nela():
    sessoes = abrir_banco("sqlite://")
    chamadas = []

    executar_agendada(sessoes, chamadas.append)

    [id_execucao] = chamadas
    with sessoes() as sessao:
        assert sessao.get(Execucao, id_execucao).Origem == OrigemExecucao.AGENDADA


def test_ignora_a_execucao_agendada_se_ja_ha_uma_em_andamento(caplog):
    sessoes = abrir_banco("sqlite://")
    em_andamento = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
    chamadas = []

    executar_agendada(sessoes, chamadas.append)

    assert chamadas == []
    # Não vira registro no banco, só um aviso no log, que diz qual está rodando.
    assert execucoes(sessoes) == [(OrigemExecucao.MANUAL, StatusExecucao.EM_ANDAMENTO)]
    [aviso] = [
        r for r in caplog.records if getattr(r, "Evento", None) == "ExecucaoAgendadaIgnorada"
    ]
    assert aviso.levelno == logging.WARNING
    assert aviso.getMessage() == (
        "execução agendada ignorada: já há uma execução em andamento "
        f"(IDExecucaoEmAndamento={em_andamento})"
    )
    assert aviso.Dados == {"IDExecucaoEmAndamento": em_andamento}


def agendador_que_avisa(tmp_path):
    """Um agendador de 30 minutos com um robô que só avisa quando roda. O job roda
    noutra thread, e o banco em memória do SQLite é um por thread: banco em arquivo."""
    rodou = threading.Event()
    sessoes = abrir_banco(f"sqlite:///{tmp_path / 'teste.db'}")
    return criar_agendador(sessoes, lambda id_execucao: rodou.set(), 30), rodou


def test_a_primeira_execucao_agendada_vem_assim_que_o_agendador_liga(tmp_path):
    antes = datetime.now(UTC)  # a primeira fica marcada para quando o job é criado
    agendador, rodou = agendador_que_avisa(tmp_path)
    assert proxima_execucao(agendador) is None  # parado

    agendador.start()
    try:
        assert rodou.wait(timeout=5)
        # O APScheduler marca a seguinte junto com a entrega do job, na mesma
        # trava que a consulta usa: depois que o robô rodou, ela já está marcada.
        proxima = proxima_execucao(agendador)
    finally:
        agendador.shutdown()

    # A seguinte vem um intervalo depois.
    assert antes + timedelta(minutes=30) <= proxima <= datetime.now(UTC) + timedelta(minutes=30)
    assert proxima_execucao(agendador) is None  # parado de novo


def test_a_primeira_execucao_agendada_roda_mesmo_se_a_api_demorou_a_subir(tmp_path):
    agendador, rodou = agendador_que_avisa(tmp_path)
    # Entre criar o job e ligar o agendador, a API levou um minuto para subir.
    agendador.modify_job(ID_DO_JOB, next_run_time=datetime.now(UTC) - timedelta(minutes=1))

    agendador.start()
    try:
        assert rodou.wait(timeout=5)
    finally:
        agendador.shutdown()
