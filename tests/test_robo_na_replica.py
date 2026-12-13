"""O robô com o Chrome e o BotCity de verdade, contra a réplica local da plataforma
(tests/replica). Cobrem o que os outros testes trocam por dublês: os seletores, as
esperas, os combos, o popup, a recarga da página e a leitura da tabela. E provocam
as falhas que a plataforma real não deixa provocar, e o Chrome em outro idioma.

Abrem o navegador, então demoram mais que os outros. Para rodar sem eles:
uv run pytest -m "not navegador".
"""

import socket
from datetime import date, time, timedelta
from pathlib import Path
from urllib.parse import urlparse

import pytest
from selenium.webdriver.common.by import By
from sqlalchemy.orm import Session, sessionmaker

from app.banco import Execucao, OrigemExecucao, StatusExecucao, StatusItem
from app.config import Configuracao
from app.execucao import iniciar_execucao
from app.navegador import abrir_navegador
from app.plataforma import rodar_na_plataforma
from app.robo import ErroNaTela, RoboAgendamento, TelaNaoRespondeu
from tests.exemplos import item_exemplo
from tests.replica import PROTOCOLO, Replica, subir_replica

pytestmark = pytest.mark.navegador

# A espera do robô por cada elemento. A réplica responde em milissegundos; a folga
# é para o CI, e é também quanto demoram os testes em que o elemento nunca aparece.
ESPERA = 2

# Um GUID válido que a réplica não conhece.
OUTRO_PROTOCOLO = "11111111-1111-4111-8111-111111111111"

# Uma data sempre no futuro: a tela recusa as do passado.
DAQUI_A_UM_MES = date.today() + timedelta(days=30)


def item(ordem=1, **mudancas):
    """Um paciente da fila. Cada ordem tem a sua hora, para dois pacientes não
    disputarem o mesmo horário do médico."""
    dados = {
        "paciente": f"Júlia Conceição {ordem}",
        "data": DAQUI_A_UM_MES,
        "hora": time(8 + ordem, 0),
    }
    return item_exemplo(ordem, **(dados | mudancas))


@pytest.fixture
def replica():
    with subir_replica() as replica:
        yield replica


@pytest.fixture(scope="module")
def navegador():
    """Um Chrome para todos os testes do robô passo a passo: abrir é o que mais demora."""
    bot = abrir_navegador(Configuracao(url_plataforma="http://127.0.0.1", protocolo=PROTOCOLO))
    yield bot
    bot.stop_browser()


def robo_na(navegador, url, tmp_path, protocolo=PROTOCOLO):
    return RoboAgendamento(navegador, url, protocolo, ESPERA, tmp_path / "evidencias")


@pytest.fixture
def robo(navegador, replica, tmp_path):
    return robo_na(navegador, replica.url, tmp_path)


# ---------- o robô, passo a passo ----------


def test_agenda_com_os_dados_da_fila(robo, replica):
    paciente = item()

    robo.abrir_tela_de_agendamento()
    assert not robo.ja_agendado(paciente)
    robo.agendar(paciente)

    assert robo.ja_agendado(paciente)
    assert replica.consultas == [
        {
            "Id": 1,
            "Paciente": "Júlia Conceição 1",
            "Data": DAQUI_A_UM_MES.isoformat(),
            "Hora": "09:00",
            "CrmMedico": "123456-SP",
            "Medico": "Dra. Helena Martins",
            "TipoConsulta": "Retorno",
        }
    ]


def test_entra_com_o_protocolo_de_novo_quando_a_sessao_cai(robo, replica):
    robo.abrir_tela_de_agendamento()
    replica.sessoes.clear()

    robo.abrir_tela_de_agendamento()

    assert urlparse(robo.bot.driver.current_url).path == "/agendamento"
    assert len(replica.sessoes) == 1  # a sessão nova


def test_espera_a_tela_lenta(robo, replica):
    # O servidor, o modal, as listas e o popup demoram, mas menos que a espera.
    replica.atraso_segundos = 0.3

    robo.abrir_tela_de_agendamento()
    robo.agendar(item())

    assert len(replica.consultas) == 1


def test_protocolo_recusado_e_falha_definitiva(navegador, replica, tmp_path):
    robo = robo_na(navegador, replica.url, tmp_path, protocolo=OUTRO_PROTOCOLO)

    with pytest.raises(ErroNaTela) as falha:
        robo.abrir_tela_de_agendamento()

    assert str(falha.value) == (
        "o site recusou o protocolo: "
        "Protocolo não encontrado. Confira o código recebido por e-mail."
    )


def test_hora_fora_do_expediente_e_recusada_pela_tela(robo, replica):
    robo.abrir_tela_de_agendamento()

    with pytest.raises(ErroNaTela) as falha:
        robo.agendar(item(hora=time(22, 0)))

    assert str(falha.value) == "a tela recusou os dados: Atendimento das 07:00 às 19:59."
    assert replica.consultas == []


def test_medico_que_nao_esta_na_lista_e_falha_definitiva(robo, replica):
    robo.abrir_tela_de_agendamento()

    with pytest.raises(ErroNaTela, match="o médico de CRM 999999-SP não está na lista"):
        robo.agendar(item(crm_medico="999999-SP", medico="Dr. Ninguém"))


def test_tipo_que_nao_esta_na_lista_e_falha_definitiva(robo, replica):
    robo.abrir_tela_de_agendamento()

    with pytest.raises(ErroNaTela, match='o tipo de consulta "Hidroterapia" não está na lista'):
        robo.agendar(item(tipo_consulta="Hidroterapia"))


def test_medico_ocupado_no_horario_e_recusado_pelo_servidor(robo, replica):
    replica.gravar_consulta(item(paciente="Quem Chegou Antes"))
    robo.abrir_tela_de_agendamento()

    with pytest.raises(ErroNaTela) as falha:
        robo.agendar(item())

    assert str(falha.value) == (
        "a plataforma recusou o agendamento: "
        "O médico já tem consulta neste horário (paciente Quem Chegou Antes)"
    )
    assert len(replica.consultas) == 1


def test_popup_diferente_da_fila_cancela_sem_gravar(robo, replica):
    # O campo do paciente aceita até 120 caracteres: o popup mostra o nome cortado.
    nome_comprido = "Maria " + "da Silva " * 15

    robo.abrir_tela_de_agendamento()
    with pytest.raises(ErroNaTela, match="o resumo do popup não bate com a fila: paciente"):
        robo.agendar(item(paciente=nome_comprido))

    assert replica.consultas == []
    assert robo.bot.driver.find_elements(By.CSS_SELECTOR, "#modal-confirmacao.aberto") == []


def test_site_fora_do_ar_e_falha_passageira(navegador, tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as soquete:  # uma porta livre, que fica fechada
        fora_do_ar = f"http://127.0.0.1:{soquete.getsockname()[1]}"
    robo = robo_na(navegador, fora_do_ar, tmp_path)

    with pytest.raises(TelaNaoRespondeu, match="a página não carregou: .*ERR_CONNECTION_REFUSED"):
        robo.abrir_tela_de_agendamento()


def test_capturar_tela_salva_um_png_e_o_html_da_pagina(robo):
    robo.abrir_tela_de_agendamento()

    caminho = robo.capturar_tela("ordem-1")

    assert Path(caminho).read_bytes().startswith(b"\x89PNG")
    html = Path(caminho).with_suffix(".html").read_text(encoding="utf-8")
    assert 'id="form-agendamento"' in html


# ---------- o Chrome em outro idioma ----------

# Em inglês, a data é MM/DD/AAAA: 03/01 digitado como DDMMAAAA vira 1º de março,
# uma data válida e errada.
TRES_DE_JANEIRO = date(date.today().year + 1, 1, 3)


def campos_pelo_script(caplog) -> list[str]:
    return [
        registro.Dados["Campo"]
        for registro in caplog.records
        if getattr(registro, "Evento", None) == "CampoPeloScript"
    ]


@pytest.fixture
def navegador_em_ingles(monkeypatch):
    """Um Chrome em inglês, como o de um Windows ou macOS em inglês, em que o
    LANGUAGE não vale. O abrir_navegador escreve o LANGUAGE no ambiente; o
    setenv o devolve no fim do teste ao que era antes."""
    monkeypatch.setattr("app.navegador.IDIOMA", "en_US")
    monkeypatch.setenv("LANGUAGE", "en_US")
    bot = abrir_navegador(Configuracao(url_plataforma="http://127.0.0.1", protocolo=PROTOCOLO))
    yield bot
    bot.stop_browser()


def test_em_portugues_a_data_e_a_hora_vao_digitadas(robo, replica, caplog):
    robo.abrir_tela_de_agendamento()
    robo.agendar(item(data=TRES_DE_JANEIRO))

    assert replica.consultas[0]["Data"] == TRES_DE_JANEIRO.isoformat()
    assert campos_pelo_script(caplog) == []


def test_em_ingles_a_data_vai_pelo_script(navegador_em_ingles, replica, tmp_path, caplog):
    robo = robo_na(navegador_em_ingles, replica.url, tmp_path)
    assert robo.bot.driver.execute_script("return navigator.language") == "en-US"

    robo.abrir_tela_de_agendamento()
    robo.agendar(item(data=TRES_DE_JANEIRO))

    [consulta] = replica.consultas
    assert (consulta["Data"], consulta["Hora"]) == (TRES_DE_JANEIRO.isoformat(), "09:00")
    # A hora em inglês tem AM/PM: digitar 0900 o deixa em branco, e o campo, vazio.
    assert campos_pelo_script(caplog) == ["data", "hora"]


# ---------- a execução inteira: a fila pela API, o robô no Chrome e o banco ----------


def rodar(replica: Replica, tmp_path: Path, sessoes: sessionmaker[Session]) -> Execucao:
    """Uma execução como a da API, com a réplica no lugar da plataforma e duas
    tentativas por paciente, o bastante para as falhas passageiras."""
    config = Configuracao(
        url_plataforma=replica.url,
        protocolo=PROTOCOLO,
        espera_segundos=ESPERA,
        tentativas=2,
        pasta_evidencias=tmp_path / "evidencias",
        pasta_logs=tmp_path / "logs",
    )
    return rodar_na_plataforma(config, sessoes, iniciar_execucao(sessoes, OrigemExecucao.MANUAL))


def status_dos_itens(execucao: Execucao) -> dict[int, tuple[StatusItem, int]]:
    return {i.Ordem: (i.Status, i.Tentativas) for i in execucao.Itens}


def test_execucao_agenda_a_fila_inteira_e_a_esvazia(replica, tmp_path, sessoes):
    replica.fila = [item(1), item(2), item(3)]

    execucao = rodar(replica, tmp_path, sessoes)

    assert execucao.Status == StatusExecucao.SUCESSO
    assert status_dos_itens(execucao) == {o: (StatusItem.SUCESSO, 1) for o in (1, 2, 3)}
    assert replica.pendentes() == []
    assert [c["Paciente"] for c in replica.consultas] == [
        "Júlia Conceição 1",
        "Júlia Conceição 2",
        "Júlia Conceição 3",
    ]


def test_consulta_ja_agendada_vira_ignorado_sem_agendar_de_novo(replica, tmp_path, sessoes):
    # Uma execução anterior agendou o 1 e parou antes de tirá-lo da fila.
    replica.fila = [item(1), item(2)]
    replica.gravar_consulta(item(1))

    execucao = rodar(replica, tmp_path, sessoes)

    assert execucao.Status == StatusExecucao.SUCESSO
    assert status_dos_itens(execucao) == {
        1: (StatusItem.IGNORADO, 1),
        2: (StatusItem.SUCESSO, 1),
    }
    assert replica.pendentes() == []
    assert len(replica.consultas) == 2


def test_tela_fora_do_ar_ganha_nova_tentativa(replica, tmp_path, sessoes):
    replica.fila = [item(1)]
    replica.agendamento_fora_do_ar = 1  # a primeira abertura da tela dá 503

    execucao = rodar(replica, tmp_path, sessoes)

    assert status_dos_itens(execucao) == {1: (StatusItem.SUCESSO, 2)}
    assert len(replica.consultas) == 1


def test_recusa_vira_falha_com_o_print_e_o_paciente_fica_na_fila(replica, tmp_path, sessoes):
    replica.fila = [item(1), item(2)]
    replica.gravar_consulta(item(2, paciente="Quem Chegou Antes"))  # o médico do 2 está ocupado

    execucao = rodar(replica, tmp_path, sessoes)

    assert execucao.Status == StatusExecucao.SUCESSO_PARCIAL
    assert status_dos_itens(execucao) == {1: (StatusItem.SUCESSO, 1), 2: (StatusItem.FALHA, 1)}
    falha = execucao.Itens[1]
    recusa = "O médico já tem consulta neste horário (paciente Quem Chegou Antes)"
    assert falha.MensagemErro == f"a plataforma recusou o agendamento: {recusa}"
    assert Path(falha.EvidenciaCaminho).read_bytes().startswith(b"\x89PNG")
    # O alerta é escrito pelo JavaScript da página: o HTML é o da hora da falha.
    html = Path(falha.EvidenciaCaminho).with_suffix(".html").read_text(encoding="utf-8")
    assert recusa in html
    assert [pendente.ordem for pendente in replica.pendentes()] == [2]


def test_servidor_que_grava_e_responde_erro_resolve_na_nova_tentativa(replica, tmp_path, sessoes):
    replica.fila = [item(1)]
    replica.erro_depois_de_gravar = 1  # grava a consulta e devolve uma página 502

    execucao = rodar(replica, tmp_path, sessoes)

    # A primeira tentativa não acha a consulta na página de erro; a segunda a acha
    # na tabela e só tira o paciente da fila, sem agendar de novo.
    assert status_dos_itens(execucao) == {1: (StatusItem.SUCESSO, 2)}
    assert len(replica.consultas) == 1
    assert replica.pendentes() == []
