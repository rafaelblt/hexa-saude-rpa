"""O que a tela deve mostrar e como o robô reage a falhas. Sem navegador: o
BotCity é um objeto falso com só o que cada teste usa."""

from datetime import date, time
from pathlib import Path

import pytest
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    InvalidSessionIdException,
    StaleElementReferenceException,
    WebDriverException,
)

from app.config import Configuracao
from app.robo import (
    LinhaTabela,
    RoboAgendamento,
    TelaNaoRespondeu,
    abrir_robo,
    divergencias,
    linha_esperada,
    resumo_esperado,
)
from tests.exemplos import item_exemplo


def test_linha_esperada_na_tabela():
    item = item_exemplo(paciente="Úrsula Exemplo", data=date(2027, 3, 8), hora=time(16, 0))

    assert linha_esperada(item) == LinhaTabela(
        paciente="Úrsula Exemplo",
        tipo_consulta="Retorno",
        quando="08/03/2027 16:00",
        medico="Dra. Helena Martins",
    )


def test_resumo_esperado_no_popup():
    item = item_exemplo(paciente="Úrsula Exemplo", data=date(2027, 3, 8), hora=time(16, 0))

    assert resumo_esperado(item) == {
        "paciente": "Úrsula Exemplo",
        "data": "08/03/2027",
        "hora": "16:00",
        "medico": "Dra. Helena Martins\nCRM 123456-SP",
        "tipo": "Retorno",
    }


def test_sem_divergencias_quando_a_tela_bate():
    esperado = resumo_esperado(item_exemplo())

    assert divergencias(esperado, dict(esperado)) == []


def test_divergencias_apontam_o_campo_diferente():
    esperado = resumo_esperado(item_exemplo())
    na_tela = esperado | {"data": "02/22/2027"}

    assert divergencias(esperado, na_tela) == ["data: esperado '22/02/2027', na tela '02/22/2027'"]


class BotFalso:
    def __init__(self, erro_ao_abrir=None, driver=None):
        self.erro_ao_abrir = erro_ao_abrir
        self.driver = driver

    def browse(self, url):
        if self.erro_ao_abrir:
            raise self.erro_ao_abrir


class DriverFalso:
    def __init__(self, erro_no_print=None, erro_no_html=None):
        self.erro_no_print = erro_no_print
        self.erro_no_html = erro_no_html

    def save_screenshot(self, caminho):
        if self.erro_no_print:
            raise self.erro_no_print
        Path(caminho).write_bytes(b"png")
        return True

    @property
    def page_source(self):
        if self.erro_no_html:
            raise self.erro_no_html
        return '<div id="erro-formulario">O médico já tem consulta neste horário</div>'


def robo_com(bot, pasta_evidencias=Path("evidencias")):
    return RoboAgendamento(bot, "https://plataforma.teste", "protocolo", 1, pasta_evidencias)


def test_erro_de_rede_ao_abrir_a_pagina_e_falha_passageira():
    # Como o Chrome avisa, com detalhes do navegador nas linhas seguintes.
    erro = WebDriverException("unknown error: net::ERR_CONNECTION_REFUSED\n  (Session info: …)")

    with pytest.raises(TelaNaoRespondeu) as falha:
        robo_com(BotFalso(erro_ao_abrir=erro)).abrir_tela_de_agendamento()

    assert str(falha.value) == "a página não carregou: unknown error: net::ERR_CONNECTION_REFUSED"


def test_outro_erro_do_navegador_ao_abrir_a_pagina_sobe_como_esta():
    erro = InvalidSessionIdException("invalid session id")

    with pytest.raises(InvalidSessionIdException):
        robo_com(BotFalso(erro_ao_abrir=erro)).abrir_tela_de_agendamento()


def test_capturar_tela_salva_o_print_e_o_html_com_o_mesmo_nome(tmp_path):
    pasta = tmp_path / "evidencias"

    caminho = robo_com(BotFalso(driver=DriverFalso()), pasta).capturar_tela("ordem-3")

    assert Path(caminho).parent == pasta
    assert Path(caminho).name.endswith("-ordem-3.png")
    assert Path(caminho).exists()
    html = Path(caminho).with_suffix(".html").read_text(encoding="utf-8")
    assert "O médico já tem consulta neste horário" in html


def test_capturar_tela_nunca_lanca_erro(tmp_path):
    caiu = WebDriverException("chrome not reachable")
    bot = BotFalso(driver=DriverFalso(erro_no_print=caiu, erro_no_html=caiu))

    assert robo_com(bot, tmp_path).capturar_tela("ordem-3") is None
    assert list(tmp_path.iterdir()) == []


def test_html_que_nao_sai_nao_impede_o_print(tmp_path):
    driver = DriverFalso(erro_no_html=WebDriverException("unexpected alert open"))

    caminho = robo_com(BotFalso(driver=driver), tmp_path).capturar_tela("ordem-3")

    assert Path(caminho).exists()
    assert not Path(caminho).with_suffix(".html").exists()


def test_print_que_nao_sai_nao_impede_o_html(tmp_path):
    driver = DriverFalso(erro_no_print=WebDriverException("unexpected alert open"))

    assert robo_com(BotFalso(driver=driver), tmp_path).capturar_tela("ordem-3") is None
    assert [arquivo.suffix for arquivo in tmp_path.iterdir()] == [".html"]


class BotQueFecha:
    def __init__(self, erro_ao_fechar=None):
        self.fechou = False
        self.erro_ao_fechar = erro_ao_fechar

    def stop_browser(self):
        self.fechou = True
        if self.erro_ao_fechar:
            raise self.erro_ao_fechar


def config_de_teste():
    return Configuracao(url_plataforma="https://plataforma.teste", protocolo="protocolo")


def test_abrir_robo_fecha_o_navegador_mesmo_depois_de_um_erro(monkeypatch):
    bot = BotQueFecha()
    monkeypatch.setattr("app.robo.abrir_navegador", lambda config: bot)

    with pytest.raises(KeyError), abrir_robo(config_de_teste()) as robo:
        assert robo.bot is bot
        raise KeyError("defeito")

    assert bot.fechou


def test_navegador_que_nao_fecha_nao_vira_erro(monkeypatch):
    bot = BotQueFecha(erro_ao_fechar=WebDriverException("chrome not reachable"))
    monkeypatch.setattr("app.robo.abrir_navegador", lambda config: bot)

    with abrir_robo(config_de_teste()):
        pass  # os pacientes já foram registrados; o problema ao fechar só vai para o log

    assert bot.fechou


class CampoCoberto:
    """Um campo que outro elemento cobre, como a lista de médicos aberta na janela pequena."""

    def __init__(self, valor):
        self.valor = valor

    def send_keys(self, texto):
        pass

    def get_property(self, nome):
        return self.valor

    def click(self):
        raise ElementClickInterceptedException(
            "element click intercepted: Element is not clickable at point (475, 634)\n"
            "  (Session info: chrome=159.0.8154.58)"
        )


class BotComCampoCoberto:
    driver = None
    # O que um Chrome em português entende da data e da hora do item_exemplo().
    VALORES = {"data": "2027-02-22", "hora": "09:00"}

    def find_element(self, seletor, *args, **kwargs):
        return CampoCoberto(self.VALORES.get(seletor, ""))


def test_clique_coberto_por_outro_elemento_e_falha_passageira():
    with pytest.raises(TelaNaoRespondeu) as falha:
        robo_com(BotComCampoCoberto()).agendar(item_exemplo())

    assert str(falha.value) == (
        "a tela mudou durante a ação: "
        "element click intercepted: Element is not clickable at point (475, 634)"
    )


class LinhaRedesenhada:
    def find_elements(self, by, seletor):
        raise StaleElementReferenceException("stale element reference: element is not attached")


class DriverComTabelaRedesenhada:
    """A tabela que o JavaScript desenha de novo enquanto o robô a lê."""

    def find_elements(self, by, seletor):
        return [LinhaRedesenhada()]


def test_tabela_redesenhada_durante_a_leitura_e_falha_passageira():
    bot = BotFalso(driver=DriverComTabelaRedesenhada())

    with pytest.raises(TelaNaoRespondeu, match="a tela mudou durante a ação: stale element"):
        robo_com(bot).ja_agendado(item_exemplo())
