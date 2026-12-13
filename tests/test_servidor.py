import threading
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.banco import Execucao, OrigemExecucao
from app.execucao import execucao_em_andamento, iniciar_execucao, rodar_execucao
from app.servidor import criar_app
from tests.exemplos import FilaFalsa, RoboFalso


@pytest.fixture
def ambiente(monkeypatch, tmp_path, url_banco):
    """A configuração pelo ambiente, longe de um .env de verdade."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("URL_PLATAFORMA", "https://plataforma.teste")
    monkeypatch.setenv("PROTOCOLO", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setenv("DATABASE_URL", url_banco)
    return tmp_path


class PlataformaFalsa:
    """No lugar do robô na plataforma, uma fila vazia, sem rede. Avisa quando a
    execução termina."""

    def __init__(self):
        self.terminou = threading.Event()

    def __call__(self, config, sessoes, id_execucao):
        robo = RoboFalso()
        execucao = rodar_execucao(sessoes, id_execucao, FilaFalsa(), lambda: nullcontext(robo))
        self.terminou.set()
        return execucao


@pytest.fixture
def plataforma(monkeypatch):
    """A API roda o robô assim que sobe: aqui, numa plataforma falsa."""
    falsa = PlataformaFalsa()
    monkeypatch.setattr("app.servidor.rodar_na_plataforma", falsa)
    return falsa


def test_ao_subir_a_api_roda_o_robo_e_marca_a_proxima_execucao(ambiente, plataforma, sessoes):
    with TestClient(criar_app()) as cliente:
        assert plataforma.terminou.wait(timeout=5)
        execucoes = cliente.get("/execucoes").json()
        metricas = cliente.get("/metricas").json()

    assert [(e["Origem"], e["Status"]) for e in execucoes] == [("AGENDADA", "SUCESSO")]
    assert metricas["ProximaExecucao"] is not None
    # O banco é o da DATABASE_URL: a execução agendada ficou nele.
    with sessoes() as sessao:
        assert sessao.scalars(select(Execucao.Origem)).all() == [OrigemExecucao.AGENDADA]


def test_ao_subir_encerra_a_execucao_presa_antes_de_rodar_o_robo(ambiente, plataforma, sessoes):
    # Uma execução que ficou EM_ANDAMENTO: a API anterior parou no meio dela.
    presa = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)

    with TestClient(criar_app()) as cliente:
        # Se a presa ainda estivesse em andamento, a execução agendada seria ignorada.
        assert plataforma.terminou.wait(timeout=5)
        execucao = cliente.get(f"/execucoes/{presa}").json()

    assert (execucao["Status"], execucao["MensagemErro"], execucao["DuracaoSegundos"]) == (
        "FALHA",
        "interrompida: a API parou antes do fim",
        None,
    )
    assert execucao_em_andamento(sessoes) is None
