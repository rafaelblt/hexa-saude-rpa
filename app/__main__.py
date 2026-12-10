"""Roda uma execução do robô pela linha de comando: python -m app"""

import logging
import sys

import httpx

from app.config import Configuracao
from app.execucao import StatusExecucao, executar, status_da_execucao
from app.fila import ClienteFila
from app.navegador import abrir_navegador
from app.robo import RoboAgendamento


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )
    # O httpx registra cada URL que chama, e a URL da fila contém o protocolo.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    config = Configuracao()
    with httpx.Client(base_url=config.url_plataforma, timeout=config.espera_segundos) as http:
        fila = ClienteFila(http, config.protocolo)
        bot = abrir_navegador(config)
        try:
            robo = RoboAgendamento(
                bot, config.url_plataforma, config.protocolo, config.espera_segundos
            )
            resultados = executar(fila, robo)
        finally:
            bot.stop_browser()

    status = status_da_execucao(resultados)
    for resultado in resultados:
        detalhe = f"  ({resultado.mensagem})" if resultado.mensagem else ""
        print(f"{resultado.ordem:>2}  {resultado.status:<9} {resultado.paciente}{detalhe}")
    print(f"Execução: {status}")
    return 0 if status == StatusExecucao.SUCESSO else 1


if __name__ == "__main__":
    sys.exit(main())
