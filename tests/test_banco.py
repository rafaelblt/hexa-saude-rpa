"""O modelo de dados num SQLite em memória, criado pelas migrations a cada teste."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, StatementError

from app.banco import (
    Execucao,
    ExecucaoItem,
    OrigemExecucao,
    StatusExecucao,
    StatusItem,
    abrir_banco,
)

INICIO = datetime(2027, 2, 22, 12, 0, tzinfo=UTC)


def nova_execucao(**campos) -> Execucao:
    padrao = dict(
        Origem=OrigemExecucao.MANUAL, Status=StatusExecucao.EM_ANDAMENTO, IniciadoEm=INICIO
    )
    return Execucao(**(padrao | campos))


def novo_item(ordem: int) -> ExecucaoItem:
    return ExecucaoItem(
        Ordem=ordem,
        Paciente=f"Paciente {ordem}",
        Status=StatusItem.SUCESSO,
        Tentativas=1,
        ProcessadoEm=INICIO,
    )


def test_guarda_a_execucao_com_os_itens_em_ordem():
    sessoes = abrir_banco("sqlite://")
    with sessoes.begin() as sessao:
        sessao.add(nova_execucao(Itens=[novo_item(2), novo_item(1)]))

    with sessoes() as sessao:
        execucao = sessao.scalars(select(Execucao)).one()
        assert (execucao.IDExecucao, execucao.Status) == (1, StatusExecucao.EM_ANDAMENTO)
        assert (execucao.TotalItens, execucao.TotalSucesso, execucao.TotalFalha) == (0, 0, 0)
        assert [item.Ordem for item in execucao.Itens] == [1, 2]
        assert {item.IDExecucao for item in execucao.Itens} == {execucao.IDExecucao}


def test_itens_somem_com_a_execucao():
    sessoes = abrir_banco("sqlite://")
    with sessoes.begin() as sessao:
        sessao.add(nova_execucao(Itens=[novo_item(1)]))
    with sessoes.begin() as sessao:
        sessao.delete(sessao.scalars(select(Execucao)).one())

    with sessoes() as sessao:
        assert sessao.scalar(select(func.count()).select_from(ExecucaoItem)) == 0


def test_data_e_hora_voltam_em_utc():
    sessoes = abrir_banco("sqlite://")
    sao_paulo = timezone(timedelta(hours=-3))
    with sessoes.begin() as sessao:
        sessao.add(nova_execucao(IniciadoEm=datetime(2027, 2, 22, 9, 0, tzinfo=sao_paulo)))

    with sessoes() as sessao:
        iniciado_em = sessao.scalars(select(Execucao.IniciadoEm)).one()

    assert iniciado_em == INICIO
    assert iniciado_em.tzinfo == UTC


def test_data_sem_fuso_e_recusada():
    sessoes = abrir_banco("sqlite://")

    with pytest.raises(StatementError, match="sem fuso"), sessoes.begin() as sessao:
        sessao.add(nova_execucao(IniciadoEm=datetime(2027, 2, 22, 12, 0)))


def test_abrir_de_novo_mantem_o_que_ja_estava_gravado(tmp_path):
    url = f"sqlite:///{tmp_path / 'execucoes.db'}"
    with abrir_banco(url).begin() as sessao:
        sessao.add(nova_execucao())

    with abrir_banco(url)() as sessao:
        assert sessao.scalar(select(func.count()).select_from(Execucao)) == 1


def test_conexao_que_o_banco_derrubou_e_trocada_antes_de_usar(tmp_path):
    # Num arquivo SQLite, como no PostgreSQL, a conexão volta para o pool e fica lá.
    sessoes = abrir_banco(f"sqlite:///{tmp_path / 'execucoes.db'}")
    with sessoes() as sessao:
        conexao = sessao.connection().connection.dbapi_connection
    # O banco reiniciou entre dois pacientes: a conexão parada no pool morreu.
    conexao.close()

    with sessoes.begin() as sessao:
        sessao.add(nova_execucao())
    with sessoes() as sessao:
        assert sessao.scalar(select(func.count()).select_from(Execucao)) == 1


def test_so_uma_execucao_em_andamento_por_vez():
    sessoes = abrir_banco("sqlite://")
    with sessoes.begin() as sessao:
        sessao.add(nova_execucao())

    with pytest.raises(IntegrityError), sessoes.begin() as sessao:
        sessao.add(nova_execucao())


def test_execucoes_terminadas_nao_contam_para_a_regra():
    sessoes = abrir_banco("sqlite://")
    with sessoes.begin() as sessao:
        sessao.add(nova_execucao(Status=StatusExecucao.SUCESSO))
        sessao.add(nova_execucao(Status=StatusExecucao.SUCESSO))
        sessao.add(nova_execucao())

    with sessoes() as sessao:
        assert sessao.scalar(select(func.count()).select_from(Execucao)) == 3
