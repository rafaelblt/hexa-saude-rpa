import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.agendador import criar_agendador, executar_agendada, proxima_execucao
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
    iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
    chamadas = []

    executar_agendada(sessoes, chamadas.append)

    assert chamadas == []
    # Não vira registro no banco, só um aviso no log.
    assert execucoes(sessoes) == [(OrigemExecucao.MANUAL, StatusExecucao.EM_ANDAMENTO)]
    [aviso] = [
        r for r in caplog.records if getattr(r, "Evento", None) == "ExecucaoAgendadaIgnorada"
    ]
    assert aviso.levelno == logging.WARNING
    assert aviso.getMessage() == "execução agendada ignorada: já há uma execução em andamento"


def test_o_job_roda_a_cada_intervalo_e_a_primeira_vem_um_intervalo_depois_de_subir():
    antes = datetime.now(UTC)
    agendador = criar_agendador(abrir_banco("sqlite://"), lambda id_execucao: None, 30)
    assert proxima_execucao(agendador) is None  # parado

    agendador.start()
    try:
        proxima = proxima_execucao(agendador)
    finally:
        agendador.shutdown()

    assert antes + timedelta(minutes=30) <= proxima <= datetime.now(UTC) + timedelta(minutes=30)
    assert proxima_execucao(agendador) is None  # parado de novo
