"""A configuração recusa, ao subir, os valores fora dos limites."""

import pytest
from pydantic import ValidationError

from app.config import Configuracao


@pytest.fixture(autouse=True)
def longe_de_um_env_de_verdade(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)


def configuracao(**campos) -> Configuracao:
    obrigatorios = {
        "url_plataforma": "https://plataforma.teste",
        "protocolo": "00000000-0000-0000-0000-000000000000",
    }
    return Configuracao(**(obrigatorios | campos))


def test_os_valores_padrao_sao_aceitos():
    config = configuracao()

    assert (config.espera_segundos, config.tentativas, config.intervalo_minutos) == (10, 3, 30)


@pytest.mark.parametrize(
    "campos",
    [
        # Com espera zero, a fila e a tela nunca respondem a tempo.
        {"espera_segundos": 0},
        {"espera_segundos": -1},
        {"tentativas": 0},
        {"intervalo_minutos": 0},
        # O .env.example traz o PROTOCOLO em branco, para preencher.
        {"protocolo": ""},
        {"url_plataforma": ""},
    ],
)
def test_recusa_os_valores_fora_dos_limites(campos):
    with pytest.raises(ValidationError):
        configuracao(**campos)
