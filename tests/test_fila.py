from datetime import date, time

import httpx
import pytest

from app.fila import ClienteFila, ErroFila, FilaIndisponivel, ItemJaRemovido

PROTOCOLO = "00000000-0000-0000-0000-000000000000"
ROTA = f"/api/listagem-paciente-candidato/{PROTOCOLO}"

ITEM_DA_API = {
    "Ordem": 1,
    "Paciente": "Kauã Exemplo",
    "Data": "2027-02-22",
    "Hora": "09:00",
    "CrmMedico": "123456-SP",
    "Medico": "Dra. Helena Martins",
    "TipoConsulta": "Retorno",
    "Removido": False,
    "RemovidoEm": None,
}


def cliente(responder) -> ClienteFila:
    """Um ClienteFila que fala com uma API falsa, sem rede."""
    transporte = httpx.MockTransport(responder)
    http = httpx.Client(base_url="https://plataforma.teste", transport=transporte)
    return ClienteFila(http, PROTOCOLO)


def responde(status: int, **corpo):
    return lambda request: httpx.Response(status, **corpo)


def test_pendentes_converte_os_itens_da_api():
    def responder(request):
        assert (request.method, request.url.path) == ("GET", ROTA)
        return httpx.Response(200, json={"Itens": [ITEM_DA_API]})

    [item] = cliente(responder).pendentes()

    assert item.ordem == 1
    assert item.paciente == "Kauã Exemplo"
    assert item.data == date(2027, 2, 22)
    assert item.hora == time(9, 0)
    assert item.crm_medico == "123456-SP"
    assert item.medico == "Dra. Helena Martins"
    assert item.tipo_consulta == "Retorno"


def test_remover_chama_a_rota_do_item():
    chamadas = []

    def responder(request):
        chamadas.append((request.method, request.url.path))
        return httpx.Response(200, json=ITEM_DA_API | {"Removido": True})

    cliente(responder).remover(1)

    assert chamadas == [("PUT", f"{ROTA}/remover/1")]


def test_remover_item_que_ja_saiu_lanca_item_ja_removido():
    responder = responde(409, json={"Mensagem": "Item 1 já foi removido"})

    with pytest.raises(ItemJaRemovido, match="Item 1 já foi removido"):
        cliente(responder).remover(1)


@pytest.mark.parametrize("status", [404, 422])
def test_recusa_da_api_vira_erro_fila_com_a_mensagem(status):
    responder = responde(status, json={"Mensagem": "Protocolo não encontrado"})

    with pytest.raises(ErroFila, match=f"HTTP {status}: Protocolo não encontrado"):
        cliente(responder).pendentes()


def test_erro_do_servidor_vira_fila_indisponivel_sem_mostrar_a_url():
    responder = responde(502, text="Bad Gateway")

    with pytest.raises(FilaIndisponivel) as erro:
        cliente(responder).pendentes()

    assert str(erro.value) == "HTTP 502: Bad Gateway"
    assert PROTOCOLO not in str(erro.value)


def test_api_que_nao_responde_vira_fila_indisponivel_sem_mostrar_a_url():
    def responder(request):
        raise httpx.ConnectTimeout(f"tempo esgotado em {request.url}", request=request)

    with pytest.raises(FilaIndisponivel) as erro:
        cliente(responder).remover(1)

    assert str(erro.value) == "a API da fila não respondeu (ConnectTimeout)"


def test_removidos_pede_a_lista_completa_e_fica_so_com_os_que_sairam():
    def responder(request):
        assert (request.method, request.url.path) == ("GET", ROTA)
        assert request.url.params["incluir_removidos"] == "true"
        removido = ITEM_DA_API | {"Ordem": 2, "Removido": True, "RemovidoEm": "2026-12-10T16:54:41"}
        return httpx.Response(200, json={"Itens": [ITEM_DA_API, removido]})

    [item] = cliente(responder).removidos()

    assert item.ordem == 2


def test_resetar_apaga_os_agendamentos_por_padrao():
    def responder(request):
        assert (request.method, request.url.path) == ("PUT", f"{ROTA}/resetar")
        assert "manter_agendamentos" not in request.url.params
        return httpx.Response(200, json={"Itens": [ITEM_DA_API]})

    [item] = cliente(responder).resetar()

    assert item.ordem == 1


def test_resetar_pode_manter_os_agendamentos():
    def responder(request):
        assert request.url.params["manter_agendamentos"] == "true"
        return httpx.Response(200, json={"Itens": [ITEM_DA_API]})

    cliente(responder).resetar(manter_agendamentos=True)
