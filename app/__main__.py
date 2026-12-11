"""Roda uma execução do robô pela linha de comando: python -m app"""

import logging
import sys

import httpx

from app.banco import StatusExecucao
from app.config import Configuracao
from app.erros import FalhaDefinitiva, FalhaPassageira
from app.execucao import ResultadoItem, executar, status_da_execucao
from app.fila import ClienteFila
from app.navegador import abrir_navegador
from app.robo import RoboAgendamento

log = logging.getLogger("app")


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
                bot,
                config.url_plataforma,
                config.protocolo,
                config.espera_segundos,
                config.pasta_evidencias,
            )
            resultados = executar(fila, robo, config.tentativas)
        except (FalhaDefinitiva, FalhaPassageira) as erro:  # a fila não respondeu
            log.error("Execução: FALHA ao ler a fila: %s", erro)
            return 1
        finally:
            bot.stop_browser()

    status = status_da_execucao(resultados)
    for resultado in resultados:
        print(_resumo(resultado))
    print(f"Execução: {status}")
    return 0 if status == StatusExecucao.SUCESSO else 1


def _resumo(resultado: ResultadoItem) -> str:
    """Ordem, status, tentativas e paciente; a mensagem e o print, se houver."""
    r = resultado
    linha = f"{r.ordem:>2}  {r.status:<9} {r.tentativas}x  {r.paciente}"
    if r.mensagem:
        linha += f"  ({r.mensagem})"
    if r.evidencia:
        linha += f"\n    print: {r.evidencia}"
    return linha


if __name__ == "__main__":
    sys.exit(main())
