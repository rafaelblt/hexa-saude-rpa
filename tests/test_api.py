from contextlib import nullcontext
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.api import criar_api
from app.banco import Execucao, OrigemExecucao, StatusExecucao, abrir_banco
from app.execucao import iniciar_execucao, rodar_execucao
from tests.exemplos import FilaFalsa, RoboFalso, item_exemplo


@pytest.fixture
def sessoes(tmp_path):
    # Um arquivo, e não o SQLite em memória: a API atende em outras threads, e no
    # SQLite em memória cada thread veria um banco diferente.
    return abrir_banco(f"sqlite:///{tmp_path / 'teste.db'}")


class RodarFalso:
    """No lugar do robô de verdade: roda a execução com a fila e o robô falsos, e
    anota cada IDExecucao que recebeu."""

    def __init__(self, sessoes, itens):
        self.sessoes = sessoes
        self.itens = itens
        self.chamadas = []

    def __call__(self, id_execucao):
        self.chamadas.append(id_execucao)
        robo = RoboFalso()
        rodar_execucao(self.sessoes, id_execucao, FilaFalsa(self.itens), lambda: nullcontext(robo))


@pytest.fixture
def rodar(sessoes):
    return RodarFalso(sessoes, [item_exemplo(1), item_exemplo(2)])


@pytest.fixture
def cliente(sessoes, rodar):
    return TestClient(criar_api(sessoes, rodar))


def execucao_terminada(
    sessoes, itens=(), recusar=(), ja_agendados=(), origem=OrigemExecucao.MANUAL
) -> int:
    id_execucao = iniciar_execucao(sessoes, origem)
    robo = RoboFalso(recusar, ja_agendados)
    rodar_execucao(sessoes, id_execucao, FilaFalsa(itens), lambda: nullcontext(robo))
    return id_execucao


# ---------- POST /execucoes ----------


def test_dispara_uma_execucao_manual_e_responde_com_o_id(cliente, rodar, sessoes):
    resposta = cliente.post("/execucoes")

    assert resposta.status_code == 202
    id_execucao = resposta.json()["IDExecucao"]
    assert resposta.json() == {"IDExecucao": id_execucao, "Status": "EM_ANDAMENTO"}
    # O TestClient espera a tarefa em segundo plano: o robô já rodou nesta execução.
    assert rodar.chamadas == [id_execucao]
    execucao = cliente.get(f"/execucoes/{id_execucao}").json()
    assert (execucao["Origem"], execucao["Status"], execucao["TotalSucesso"]) == (
        "MANUAL",
        "SUCESSO",
        2,
    )


def test_recusa_com_409_se_ja_ha_uma_execucao_em_andamento(cliente, rodar, sessoes):
    em_andamento = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)

    resposta = cliente.post("/execucoes")

    assert resposta.status_code == 409
    # Além da mensagem, qual execução está rodando, para acompanhá-la.
    assert resposta.json() == {
        "Mensagem": "Execução recusada: já há uma execução em andamento",
        "IDExecucaoEmAndamento": em_andamento,
    }
    assert rodar.chamadas == []
    # A recusada não é registrada, e a que estava em andamento segue nela.
    with sessoes() as sessao:
        [execucao] = sessao.scalars(select(Execucao)).all()
    assert (execucao.IDExecucao, execucao.Status) == (em_andamento, StatusExecucao.EM_ANDAMENTO)


def test_o_409_vem_sem_o_id_se_a_execucao_terminou_antes_da_consulta(cliente, sessoes, monkeypatch):
    iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)
    # Ela termina entre a recusa do banco e a consulta de qual execução está rodando.
    monkeypatch.setattr("app.execucao.execucao_em_andamento", lambda sessoes: None)

    resposta = cliente.post("/execucoes")

    assert resposta.status_code == 409
    assert resposta.json()["IDExecucaoEmAndamento"] is None


def test_o_swagger_documenta_o_corpo_do_409(cliente):
    openapi = cliente.get("/openapi.json").json()

    resposta = openapi["paths"]["/execucoes"]["post"]["responses"]["409"]
    esquema = resposta["content"]["application/json"]["schema"]
    assert esquema == {"$ref": "#/components/schemas/Recusa"}
    campos = openapi["components"]["schemas"]["Recusa"]["properties"]
    assert set(campos) == {"Mensagem", "IDExecucaoEmAndamento"}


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


def test_limite_invalido_da_422_no_formato_da_plataforma(cliente):
    resposta = cliente.get("/execucoes", params={"Limite": 0})

    assert resposta.status_code == 422
    motivo = "Input should be greater than or equal to 1"
    assert resposta.json() == {
        "Mensagem": motivo,
        "Erros": [{"Campo": "Limite", "Mensagem": motivo}],
    }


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


def test_id_que_nao_e_numero_da_422_com_o_campo(cliente):
    resposta = cliente.get("/execucoes/abc")

    assert resposta.status_code == 422
    assert [erro["Campo"] for erro in resposta.json()["Erros"]] == ["IDExecucao"]


def test_erro_inesperado_da_500_sem_o_texto_da_excecao(sessoes, rodar):
    def falhar():
        raise RuntimeError("detalhe interno")

    # Uma falha que nenhuma rota trata: a da próxima execução, no GET /metricas.
    api = criar_api(sessoes, rodar, proxima_execucao=falhar)

    resposta = TestClient(api, raise_server_exceptions=False).get("/metricas")

    assert resposta.status_code == 500
    assert resposta.json() == {"Mensagem": "Erro interno; o detalhe está no log da API"}
    # Depois de responder, a exceção segue adiante, e o traceback chega ao log.
    with pytest.raises(RuntimeError, match="detalhe interno"):
        TestClient(api).get("/metricas")


def test_swagger_exposto_pela_propria_api(cliente):
    assert cliente.get("/docs").status_code == 200
    assert "/execucoes/{IDExecucao}" in cliente.get("/openapi.json").json()["paths"]


def test_o_swagger_documenta_o_422_no_formato_da_plataforma(cliente):
    openapi = cliente.get("/openapi.json").json()

    for rota in ["/execucoes", "/execucoes/{IDExecucao}"]:
        resposta = openapi["paths"][rota]["get"]["responses"]["422"]
        esquema = resposta["content"]["application/json"]["schema"]
        assert esquema == {"$ref": "#/components/schemas/ErroValidacao"}
    # O 422 padrão do FastAPI, com o "detail", não sobra em nenhuma rota.
    assert "HTTPValidationError" not in openapi["components"]["schemas"]


def test_a_raiz_leva_ao_swagger_sem_aparecer_nele(cliente):
    resposta = cliente.get("/", follow_redirects=False)

    assert resposta.status_code == 307
    assert resposta.headers["location"] == "/docs"
    assert "/" not in cliente.get("/openapi.json").json()["paths"]


# ---------- GET /metricas ----------


def com_duracao(sessoes, id_execucao, segundos):
    """Fixa a duração, que num teste seria quase zero."""
    with sessoes.begin() as sessao:
        sessao.get(Execucao, id_execucao).DuracaoSegundos = segundos


def test_metricas_sem_nenhuma_execucao(sessoes, rodar):
    proxima = datetime(2026, 12, 12, 15, 30, tzinfo=UTC)
    cliente = TestClient(criar_api(sessoes, rodar, lambda: proxima))

    assert cliente.get("/metricas").json() == {
        "TotalExecucoes": 0,
        # Todos os status e origens aparecem, mesmo sem nenhuma execução.
        "ExecucoesPorStatus": {"EM_ANDAMENTO": 0, "SUCESSO": 0, "SUCESSO_PARCIAL": 0, "FALHA": 0},
        "ExecucoesPorOrigem": {"MANUAL": 0, "AGENDADA": 0},
        "TotalItensSucesso": 0,
        "TotalItensFalha": 0,
        "TotalItensIgnorados": 0,
        "TaxaSucesso": None,
        "DuracaoMediaSegundos": None,
        "UltimaExecucao": None,
        "ProximaExecucao": "2026-12-12T15:30:00Z",
    }


def test_metricas_somam_os_pacientes_de_todas_as_execucoes(cliente, sessoes):
    itens = [item_exemplo(ordem) for ordem in (1, 2, 3, 4)]
    # 2 sucessos, 1 falha e 1 que já estava agendado.
    primeira = execucao_terminada(sessoes, itens, recusar={3}, ja_agendados={4})
    # Mais 1 sucesso.
    segunda = execucao_terminada(sessoes, [item_exemplo(5)], origem=OrigemExecucao.AGENDADA)
    com_duracao(sessoes, primeira, 30.0)
    com_duracao(sessoes, segunda, 10.0)
    # Uma em andamento, sem duração: fica fora da média.
    terceira = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)

    metricas = cliente.get("/metricas").json()

    assert metricas["TotalExecucoes"] == 3
    assert (
        metricas["TotalItensSucesso"],
        metricas["TotalItensFalha"],
        metricas["TotalItensIgnorados"],
    ) == (3, 1, 1)
    # 3 sucessos entre os 4 pacientes que o robô tentou; o ignorado fica fora.
    assert metricas["TaxaSucesso"] == 75.0
    assert metricas["DuracaoMediaSegundos"] == 20.0
    assert (metricas["UltimaExecucao"]["IDExecucao"], metricas["UltimaExecucao"]["Status"]) == (
        terceira,
        "EM_ANDAMENTO",
    )


def test_metricas_contam_as_execucoes_por_status(cliente, sessoes):
    execucao_terminada(sessoes, [item_exemplo(1)])  # SUCESSO
    execucao_terminada(sessoes)  # a fila vazia também termina com SUCESSO
    execucao_terminada(sessoes, [item_exemplo(1)], recusar={1})  # FALHA
    iniciar_execucao(sessoes, OrigemExecucao.MANUAL)  # EM_ANDAMENTO

    metricas = cliente.get("/metricas").json()

    # Nenhuma terminou com SUCESSO_PARCIAL, e ele aparece assim mesmo, com 0.
    assert metricas["ExecucoesPorStatus"] == {
        "EM_ANDAMENTO": 1,
        "SUCESSO": 2,
        "SUCESSO_PARCIAL": 0,
        "FALHA": 1,
    }
    assert metricas["TotalExecucoes"] == 4


def test_metricas_contam_as_execucoes_por_origem(cliente, sessoes):
    execucao_terminada(sessoes, origem=OrigemExecucao.AGENDADA)
    execucao_terminada(sessoes, origem=OrigemExecucao.AGENDADA)
    execucao_terminada(sessoes, origem=OrigemExecucao.MANUAL)

    assert cliente.get("/metricas").json()["ExecucoesPorOrigem"] == {"MANUAL": 1, "AGENDADA": 2}


def test_metricas_sem_agendador_nao_tem_proxima_execucao(cliente):
    assert cliente.get("/metricas").json()["ProximaExecucao"] is None


# ---------- GET /saude ----------


def test_saude_ok_quando_o_banco_responde(cliente, rodar):
    resposta = cliente.get("/saude")

    assert (resposta.status_code, resposta.json()) == (200, {"Status": "OK"})
    assert rodar.chamadas == []  # não toca o robô


def test_saude_503_quando_o_banco_nao_responde(tmp_path, rodar):
    # Um SQLite numa pasta que não existe: a conexão falha, como com o banco fora do ar.
    sem_banco = sessionmaker(create_engine(f"sqlite:///{tmp_path / 'nao-existe' / 'teste.db'}"))
    cliente = TestClient(criar_api(sem_banco, rodar))

    resposta = cliente.get("/saude")

    assert resposta.status_code == 503
    assert resposta.json() == {
        "Mensagem": "O banco não respondeu: (sqlite3.OperationalError) unable to open database file"
    }
