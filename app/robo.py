"""O robô na tela de agendamento: entra, confere a tabela, preenche e confirma."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from botcity.web import By, WebBot
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from app.config import Configuracao
from app.erros import FalhaDefinitiva, FalhaPassageira, primeira_linha
from app.fila import ItemFila
from app.logs import evento
from app.navegador import abrir_navegador

log = logging.getLogger(__name__)


class ErroNaTela(FalhaDefinitiva):
    """A tela recusou o agendamento ou mostrou algo diferente da fila."""


class TelaNaoRespondeu(FalhaPassageira):
    """Um elemento não apareceu a tempo, a página não carregou, a tela mudou no meio
    de uma ação, ou a página que voltou do "Confirmar" não mostrou nem a recusa nem
    a consulta."""


# A tela mudou entre achar um elemento e usá-lo: outro elemento o cobriu na hora do
# clique (uma lista aberta, um aviso, uma animação, a janela redimensionada), ou o
# JavaScript da página o desenhou de novo. A nova tentativa recomeça da tela.
_A_TELA_MUDOU = (ElementClickInterceptedException, StaleElementReferenceException)


# Escreve o value de um campo e avisa a página, com os eventos que a digitação
# dispara, para o script dela perceber a mudança.
_ESCREVER_VALUE = """
const [campo, valor] = arguments;
campo.value = valor;
campo.dispatchEvent(new Event("input", {bubbles: true}));
campo.dispatchEvent(new Event("change", {bubbles: true}));
"""


@contextmanager
def _se_a_tela_mudar() -> Iterator[None]:
    """Traduz as mudanças da tela no meio de uma ação em TelaNaoRespondeu."""
    try:
        yield
    except _A_TELA_MUDOU as erro:
        motivo = primeira_linha(erro.msg or type(erro).__name__)
        raise TelaNaoRespondeu(f"a tela mudou durante a ação: {motivo}") from None


@dataclass(frozen=True)
class LinhaTabela:
    """Uma consulta da tabela "Consultas agendadas", como aparece na tela."""

    paciente: str
    tipo_consulta: str
    quando: str  # DD/MM/AAAA HH:MM
    medico: str


def linha_esperada(item: ItemFila) -> LinhaTabela:
    """Como a consulta do item aparece na tabela depois de agendada."""
    return LinhaTabela(
        paciente=item.paciente,
        tipo_consulta=item.tipo_consulta,
        quando=f"{item.data:%d/%m/%Y} {item.hora:%H:%M}",
        medico=item.medico,
    )


def resumo_esperado(item: ItemFila) -> dict[str, str]:
    """O que o popup de confirmação deve mostrar para o item, campo a campo."""
    return {
        "paciente": item.paciente,
        "data": f"{item.data:%d/%m/%Y}",
        "hora": f"{item.hora:%H:%M}",
        "medico": f"{item.medico}\nCRM {item.crm_medico}",
        "tipo": item.tipo_consulta,
    }


def divergencias(esperado: dict[str, str], na_tela: dict[str, str]) -> list[str]:
    """Os campos em que a tela mostra algo diferente do esperado."""
    return [
        f"{campo}: esperado {valor!r}, na tela {na_tela.get(campo)!r}"
        for campo, valor in esperado.items()
        if na_tela.get(campo) != valor
    ]


class RoboAgendamento:
    """Os passos na tela, como uma pessoa faria."""

    def __init__(
        self,
        bot: WebBot,
        url_plataforma: str,
        protocolo: str,
        espera_segundos: float,
        pasta_evidencias: Path,
    ):
        self.bot = bot
        self.url = url_plataforma
        self.protocolo = protocolo
        self.espera_segundos = espera_segundos
        self.pasta_evidencias = pasta_evidencias

    # ---------- os passos que a execução usa ----------

    def abrir_tela_de_agendamento(self) -> None:
        """Carrega a tela do zero, com o formulário vazio; entra de novo se a sessão caiu."""
        with _se_a_tela_mudar():
            self._abrir(f"{self.url}/agendamento")
            if "/agendamento" not in self.bot.driver.current_url:  # sem sessão, volta ao início
                self._entrar_com_protocolo()

    def ja_agendado(self, item: ItemFila) -> bool:
        """Se a consulta do item já está na tabela "Consultas agendadas"."""
        with _se_a_tela_mudar():
            return linha_esperada(item) in self._linhas_da_tabela()

    def agendar(self, item: ItemFila) -> None:
        """Preenche, confere o popup e confirma; só aceita o sucesso com a consulta na tabela."""
        with _se_a_tela_mudar():
            self._preencher(item)
            self._abrir_popup()
            self._conferir_popup(item)
            self._confirmar()
            erro = self._texto_do_alerta("erro-formulario")
        if erro:
            raise ErroNaTela(f"a plataforma recusou o agendamento: {erro}")
        if not self.ja_agendado(item):
            # Sem recusa na tela, nada diz que tentar de novo daria no mesmo: a página
            # pode ser um erro do servidor ou da rede, com a consulta gravada ou não.
            # A nova tentativa confere a tabela antes de agendar, então não duplica.
            raise TelaNaoRespondeu("a consulta não apareceu na tabela depois de confirmar")

    def capturar_tela(self, nome: str) -> str | None:
        """Salva um print da tela e, ao lado, o HTML da página, com o mesmo nome, e
        devolve o caminho do print. Um completa o outro: o HTML mostra os ids, os
        elementos escondidos e o texto inteiro dos alertas; o print mostra o que foi
        digitado nos campos, que não entra no HTML. Nunca lança erro: a evidência é
        um extra da falha e não pode escondê-la."""
        caminho = self.pasta_evidencias / f"{datetime.now():%Y%m%d-%H%M%S}-{nome}.png"
        print_salvo = self._salvar_print(caminho)
        self._salvar_html(caminho.with_suffix(".html"))
        return print_salvo

    def _salvar_print(self, caminho: Path) -> str | None:
        try:
            caminho.parent.mkdir(parents=True, exist_ok=True)
            # O save_screenshot do BotCity grava uma imagem preta quando a captura
            # falha; o do Selenium devolve False ou lança, e um print preto não
            # serviria de evidência.
            if self.bot.driver.save_screenshot(str(caminho)):
                return str(caminho)
            log.warning("não deu para salvar o print em %s", caminho, extra=evento("PrintNaoSalvo"))
        except Exception as erro:
            log.warning(
                "não deu para capturar a tela: %s",
                primeira_linha(str(erro)),
                extra=evento("PrintNaoSalvo"),
            )
        return None

    def _salvar_html(self, caminho: Path) -> None:
        try:
            caminho.parent.mkdir(parents=True, exist_ok=True)
            # O page_source do Selenium é o HTML da página como está agora, com o que
            # o JavaScript mudou; o do BotCity devolve a página lida pelo BeautifulSoup.
            caminho.write_text(self.bot.driver.page_source, encoding="utf-8")
        except Exception as erro:
            log.warning(
                "não deu para salvar o HTML da página: %s",
                primeira_linha(str(erro)),
                extra=evento("HtmlNaoSalvo"),
            )

    # ---------- entrada ----------

    def _entrar_com_protocolo(self) -> None:
        self._abrir(self.url)
        self._achar("btn-agendar-consulta", clicavel=True).click()
        self._achar("#modal-protocolo.aberto", By.CSS_SELECTOR)
        self._achar("input-protocolo").send_keys(self.protocolo)
        self._achar("btn-validar-protocolo", clicavel=True).click()
        try:
            self._esperar(EC.url_contains("/agendamento"), "o site não respondeu ao protocolo")
        except TelaNaoRespondeu:
            # Recusado, o site volta à página inicial com a mensagem no modal.
            recusa = self._texto_do_alerta("erro-protocolo")
            if recusa:
                raise ErroNaTela(f"o site recusou o protocolo: {recusa}") from None
            raise

    def _abrir(self, url: str) -> None:
        """Navega até a URL. Erro de rede e demora viram falha passageira."""
        try:
            self.bot.browse(url)
        except WebDriverException as erro:
            if isinstance(erro, TimeoutException) or "net::ERR_" in (erro.msg or ""):
                motivo = primeira_linha(erro.msg or type(erro).__name__)
                raise TelaNaoRespondeu(f"a página não carregou: {motivo}") from None
            raise

    # ---------- formulário ----------

    def _preencher(self, item: ItemFila) -> None:
        self._achar("paciente").send_keys(item.paciente)
        self._digitar_conferindo("data", f"{item.data:%d%m%Y}", item.data.isoformat())
        self._digitar_conferindo("hora", f"{item.hora:%H%M}", f"{item.hora:%H:%M}")
        self._escolher_medico(item.crm_medico)
        self._escolher_tipo(item.tipo_consulta)

    def _digitar_conferindo(self, id_do_campo: str, digitado: str, valor: str) -> None:
        """Digita a data ou a hora e confere o que o campo entendeu.

        O que se digita segue o formato do idioma do Chrome. Em português, que o
        app/navegador.py garante no Linux e no Docker, a data é DD/MM/AAAA e a hora
        tem 24 horas. No Windows e no macOS, o Chrome segue o idioma do sistema: em
        inglês, a data é MM/DD/AAAA, e "03012027" vira 1º de março. O value do campo
        é sempre AAAA-MM-DD ou HH:MM, em qualquer idioma: se ele não bate com a
        fila, o robô o escreve pelo script. O popup confere o resultado depois.
        """
        campo = self._achar(id_do_campo)
        campo.send_keys(digitado)
        entendido = campo.get_property("value")
        if entendido != valor:
            log.warning(
                "o campo %s entendeu %r, e não %r; o valor vai pelo script",
                id_do_campo,
                entendido,
                valor,
                extra=evento("CampoPeloScript", Campo=id_do_campo, Entendido=entendido),
            )
            self.bot.driver.execute_script(_ESCREVER_VALUE, campo, valor)

    def _escolher_medico(self, crm: str) -> None:
        """Filtra a lista pelo CRM e clica na opção daquele CRM."""
        campo = self._achar("medico", clicavel=True)
        campo.click()
        campo.send_keys(crm)
        seletor = f'#lista-medico li[data-valor="{crm}"]'
        try:
            opcao = self._achar(seletor, By.CSS_SELECTOR, clicavel=True)
        except TelaNaoRespondeu:  # o filtro é na própria página: se não veio, não existe
            raise ErroNaTela(f"o médico de CRM {crm} não está na lista") from None
        opcao.click()

    def _escolher_tipo(self, descricao: str) -> None:
        """Filtra a lista pela descrição e clica na opção de texto exato.

        O filtro casa com pedaços do texto: "Consulta" traz também "Primeira
        Consulta" e "Teleconsulta". Por isso a escolha é pelo texto inteiro.
        """
        campo = self._achar("tipo-consulta", clicavel=True)
        campo.click()
        campo.send_keys(descricao)
        seletor = '#lista-tipo-consulta li[role="option"]'
        nao_esta = f'o tipo de consulta "{descricao}" não está na lista'
        try:
            self._achar(seletor, By.CSS_SELECTOR)
        except TelaNaoRespondeu:  # nenhuma opção passou no filtro
            raise ErroNaTela(nao_esta) from None
        opcoes = self.bot.driver.find_elements(By.CSS_SELECTOR, seletor)
        exatas = [opcao for opcao in opcoes if opcao.text.strip() == descricao]
        if len(exatas) != 1:
            raise ErroNaTela(nao_esta)
        exatas[0].click()

    # ---------- popup ----------

    def _abrir_popup(self) -> None:
        self._achar("btn-agendar", clicavel=True).click()
        try:
            self._achar("#modal-confirmacao.aberto", By.CSS_SELECTOR)
        except TelaNaoRespondeu:
            # Com mensagens embaixo dos campos, a tela recusou os dados, e isso
            # se repetiria. Sem mensagem, pode ter sido só demora.
            erros = self._erros_dos_campos()
            if erros:
                raise ErroNaTela(f"a tela recusou os dados: {erros}") from None
            raise

    def _erros_dos_campos(self) -> str:
        """As mensagens que a validação da tela pôs embaixo dos campos."""
        mensagens = self.bot.driver.find_elements(By.CSS_SELECTOR, "[data-erro-de]")
        return "; ".join(mensagem.text for mensagem in mensagens if mensagem.text)

    def _conferir_popup(self, item: ItemFila) -> None:
        """Confere o resumo contra a fila; se algo divergir, cancela sem gravar."""
        esperado = resumo_esperado(item)
        na_tela = {campo: self._achar(f"resumo-{campo}").text for campo in esperado}
        diferencas = divergencias(esperado, na_tela)
        if diferencas:
            self._achar("btn-cancelar", clicavel=True).click()
            raise ErroNaTela("o resumo do popup não bate com a fila: " + "; ".join(diferencas))

    def _confirmar(self) -> None:
        """Confirma e espera a página nova que o servidor devolve."""
        botao = self._achar("btn-confirmar", clicavel=True)
        botao.click()
        self._esperar(EC.staleness_of(botao), "a página não recarregou depois de confirmar")
        self._esperar(
            lambda driver: driver.execute_script("return document.readyState") == "complete",
            "a página nova não terminou de carregar",
        )

    def _texto_do_alerta(self, id_do_alerta: str) -> str:
        """O texto de um alerta de erro da página; vazio se ele não existe ou está vazio."""
        alertas = self.bot.driver.find_elements(By.ID, id_do_alerta)
        return alertas[0].text if alertas else ""

    # ---------- tabela ----------

    def _linhas_da_tabela(self) -> list[LinhaTabela]:
        # O script da página desenha a tabela enquanto ela carrega, e a navegação
        # só termina depois do carregamento: aqui a tabela já está pronta.
        linhas = []
        for tr in self.bot.driver.find_elements(By.CSS_SELECTOR, "#tabela-agendamentos tbody tr"):
            _, paciente, quando = tr.find_elements(By.TAG_NAME, "td")
            nome, tipo = _texto_e_detalhe(paciente)
            data_hora, medico = _texto_e_detalhe(quando)
            linhas.append(LinhaTabela(nome, tipo, data_hora, medico))
        return linhas

    # ---------- esperas ----------

    def _achar(self, seletor: str, by: str = By.ID, clicavel: bool = False) -> WebElement:
        """O find_element do BotCity, que espera o elemento; lança erro em vez de devolver None."""
        elemento = self.bot.find_element(
            seletor,
            by,
            waiting_time=int(self.espera_segundos * 1000),
            ensure_visible=True,
            ensure_clickable=clicavel,
        )
        if elemento is None:
            raise TelaNaoRespondeu(f"não apareceu na tela em {self.espera_segundos:g} s: {seletor}")
        return elemento

    def _esperar(self, condicao, mensagem: str) -> None:
        """A espera explícita do Selenium, para o que o find_element do BotCity não cobre."""
        try:
            WebDriverWait(self.bot.driver, self.espera_segundos).until(condicao)
        except TimeoutException:
            raise TelaNaoRespondeu(mensagem) from None


@contextmanager
def abrir_robo(config: Configuracao) -> Iterator[RoboAgendamento]:
    """Abre o Chrome e entrega o robô; no fim, fecha o Chrome, mesmo depois de um erro."""
    bot = abrir_navegador(config)
    try:
        yield RoboAgendamento(
            bot,
            config.url_plataforma,
            config.protocolo,
            config.espera_segundos,
            config.pasta_evidencias,
        )
    finally:
        try:
            bot.stop_browser()
        except Exception as erro:  # o Chrome já tinha caído; os pacientes já estão registrados
            log.warning(
                "não deu para fechar o navegador: %s",
                primeira_linha(str(erro)),
                extra=evento("NavegadorNaoFechou"),
            )


def _texto_e_detalhe(celula: WebElement) -> tuple[str, str]:
    """Separa o texto da célula do detalhe que vem embaixo, num <small>."""
    detalhe = celula.find_element(By.TAG_NAME, "small").get_attribute("textContent")
    texto = celula.get_attribute("textContent").removesuffix(detalhe)
    return texto.strip(), detalhe.strip()
