"""Abre o Chrome pelo BotCity, já configurado para a tela de agendamento."""

import os

from botcity.web import WebBot
from botcity.web.browsers.chrome import default_options
from selenium.webdriver.common.selenium_manager import SeleniumManager

from app.config import Configuracao

# O idioma do navegador define o formato dos campos de data e hora. Em português,
# eles esperam DD/MM/AAAA e 24 horas, que é como o robô digita. No Linux, o Chrome
# ignora o --lang e escolhe o idioma pela variável de ambiente LANGUAGE.
IDIOMA = "pt_BR"


def abrir_navegador(config: Configuracao) -> WebBot:
    os.environ["LANGUAGE"] = IDIOMA

    opcoes = default_options(headless=config.headless, binary_path=config.chrome_bin)
    opcoes.add_argument("--window-size=1366,900")
    opcoes.add_argument("--disable-dev-shm-usage")  # o /dev/shm do Docker é pequeno

    bot = WebBot()
    bot.headless = config.headless
    bot.options = opcoes
    bot.driver_path = config.chromedriver or _chromedriver_do_selenium_manager()
    bot.start_browser()
    return bot


def _chromedriver_do_selenium_manager() -> str:
    """O BotCity não baixa o chromedriver sozinho; o Selenium Manager, que vem no Selenium, sim."""
    return SeleniumManager().binary_paths(["--browser", "chrome"])["driver_path"]
