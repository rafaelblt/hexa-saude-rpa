import pytest
from fastapi.testclient import TestClient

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

    assert (ambiente / "teste.db").exists()
