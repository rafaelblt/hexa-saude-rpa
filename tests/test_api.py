from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient

from app.api import criar_api
from app.banco import OrigemExecucao, abrir_banco
from app.execucao import iniciar_execucao, rodar_execucao
from tests.exemplos import FilaFalsa, RoboFalso, item_exemplo


@pytest.fixture
def sessoes(tmp_path):
    # Um arquivo, e não o SQLite em memória: a API atende em outras threads, e no
    # SQLite em memória cada thread veria um banco diferente.
    return abrir_banco(f"sqlite:///{tmp_path / 'teste.db'}")


@pytest.fixture
def cliente(sessoes):
    return TestClient(criar_api(sessoes))


def execucao_terminada(sessoes, itens=(), recusar=(), origem=OrigemExecucao.MANUAL) -> int:
    id_execucao = iniciar_execucao(sessoes, origem)
    robo = RoboFalso(recusar)
    rodar_execucao(sessoes, id_execucao, FilaFalsa(itens), lambda: nullcontext(robo))
    return id_execucao


# ---------- GET /execucoes ----------


def test_lista_as_execucoes_da_mais_nova_para_a_mais_antiga(cliente, sessoes):
    primeira = execucao_terminada(sessoes, [item_exemplo(1)])
    segunda = execucao_terminada(sessoes, origem=OrigemExecucao.AGENDADA)

    resposta = cliente.get("/execucoes")

    assert resposta.status_code == 200
    assert [e["IDExecucao"] for e in resposta.json()] == [segunda, primeira]
    execucao = resposta.json()[1]
    # Os campos da Execucao do enunciado, em PascalCase, sem os pacientes.
    assert list(execucao) == [
        "IDExecucao",
        "Origem",
        "Status",
        "IniciadoEm",
        "FinalizadoEm",
        "DuracaoSegundos",
        "TotalItens",
        "TotalSucesso",
        "TotalFalha",
        "MensagemErro",
    ]
    assert (execucao["Origem"], execucao["Status"], execucao["TotalSucesso"]) == (
        "MANUAL",
        "SUCESSO",
        1,
    )


def test_as_datas_saem_em_utc(cliente, sessoes):
    execucao_terminada(sessoes)

    [execucao] = cliente.get("/execucoes").json()

    assert execucao["IniciadoEm"].endswith("Z")


def test_lista_so_as_ultimas_com_limite(cliente, sessoes):
    ids = [execucao_terminada(sessoes) for _ in range(3)]

    resposta = cliente.get("/execucoes", params={"Limite": 2})

    assert [e["IDExecucao"] for e in resposta.json()] == [ids[2], ids[1]]


def test_lista_vazia(cliente):
    assert cliente.get("/execucoes").json() == []


# ---------- GET /execucoes/{IDExecucao} ----------


def test_detalha_a_execucao_com_os_pacientes_na_ordem_da_fila(cliente, sessoes):
    id_execucao = execucao_terminada(sessoes, [item_exemplo(1), item_exemplo(2)], recusar={2})

    resposta = cliente.get(f"/execucoes/{id_execucao}")

    assert resposta.status_code == 200
    execucao = resposta.json()
    assert (execucao["Status"], execucao["TotalSucesso"], execucao["TotalFalha"]) == (
        "SUCESSO_PARCIAL",
        1,
        1,
    )
    sucesso, falha = execucao["Itens"]
    assert (sucesso["Ordem"], sucesso["Status"], sucesso["MensagemErro"]) == (1, "SUCESSO", None)
    assert list(falha) == [
        "IDExecucaoItem",
        "Ordem",
        "Paciente",
        "Status",
        "Tentativas",
        "MensagemErro",
        "EvidenciaCaminho",
        "ProcessadoEm",
    ]
    assert (falha["Ordem"], falha["Status"], falha["MensagemErro"]) == (
        2,
        "FALHA",
        "a plataforma recusou",
    )
    assert falha["EvidenciaCaminho"] == "evidencias/ordem-2.png"


def test_execucao_inexistente_da_404_no_formato_da_plataforma(cliente):
    resposta = cliente.get("/execucoes/99")

    assert resposta.status_code == 404
    assert resposta.json() == {"Mensagem": "Execução 99 não encontrada"}


def test_rota_inexistente_tambem_responde_com_mensagem(cliente):
    resposta = cliente.get("/nao-existe")

    assert resposta.status_code == 404
    assert resposta.json() == {"Mensagem": "Not Found"}


def test_swagger_exposto_pela_propria_api(cliente):
    assert cliente.get("/docs").status_code == 200
    assert "/execucoes/{IDExecucao}" in cliente.get("/openapi.json").json()["paths"]
