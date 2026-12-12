import pytest
from fastapi.testclient import TestClient

from app.banco import OrigemExecucao, abrir_banco
from app.execucao import execucao_em_andamento, iniciar_execucao
from app.servidor import criar_app


@pytest.fixture
def ambiente(monkeypatch, tmp_path):
    """A configuração pelo ambiente, longe de um .env de verdade."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("URL_PLATAFORMA", "https://plataforma.teste")
    monkeypatch.setenv("PROTOCOLO", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'teste.db'}")
    return tmp_path


def test_a_api_le_a_configuracao_e_abre_o_banco_dela(ambiente):
    with TestClient(criar_app()) as cliente:
        assert cliente.get("/execucoes").json() == []
        # O agendador subiu junto: a próxima execução agendada está marcada.
        assert cliente.get("/metricas").json()["ProximaExecucao"] is not None

    assert (ambiente / "teste.db").exists()


def test_ao_subir_encerra_a_execucao_que_ficou_presa(ambiente):
    # Uma execução que ficou EM_ANDAMENTO: a API anterior parou no meio dela.
    sessoes = abrir_banco(f"sqlite:///{ambiente / 'teste.db'}")
    presa = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)

    with TestClient(criar_app()) as cliente:
        execucao = cliente.get(f"/execucoes/{presa}").json()

    assert (execucao["Status"], execucao["MensagemErro"], execucao["DuracaoSegundos"]) == (
        "FALHA",
        "interrompida: a API parou antes do fim",
        None,
    )
    # Destravada: a próxima execução não será recusada.
    assert execucao_em_andamento(sessoes) is None
