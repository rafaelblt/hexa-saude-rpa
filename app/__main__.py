"""Roda uma execução do robô pela linha de comando: python -m app"""

import logging
import sys

import httpx

from app.banco import ExecucaoItem, OrigemExecucao, StatusExecucao, abrir_banco
from app.config import Configuracao
from app.execucao import ExecucaoEmAndamento, iniciar_execucao, rodar_execucao
from app.fila import ClienteFila
from app.robo import abrir_robo


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )
    # O httpx registra cada URL que chama, e a URL da fila contém o protocolo.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    config = Configuracao()
    sessoes = abrir_banco(config.database_url)
    with httpx.Client(base_url=config.url_plataforma, timeout=config.espera_segundos) as http:
        fila = ClienteFila(http, config.protocolo)
        try:
            # Pedida por alguém, como pela API: origem MANUAL.
            id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
        except ExecucaoEmAndamento as erro:
            print(f"Execução recusada: {erro}. Tente de novo quando ela terminar.")
            return 1
        execucao = rodar_execucao(
            sessoes, id_execucao, fila, lambda: abrir_robo(config), config.tentativas
        )

    for item in execucao.Itens:
        print(_resumo(item))
    print(f"Execução {execucao.IDExecucao}: {execucao.Status} em {execucao.DuracaoSegundos:.1f} s")
    if execucao.MensagemErro:
        print(f"  ({execucao.MensagemErro})")
    return 0 if execucao.Status == StatusExecucao.SUCESSO else 1


def _resumo(item: ExecucaoItem) -> str:
    """Ordem, status, tentativas e paciente; a mensagem e o print, se houver."""
    linha = f"{item.Ordem:>2}  {item.Status:<9} {item.Tentativas}x  {item.Paciente}"
    if item.MensagemErro:
        linha += f"  ({item.MensagemErro})"
    if item.EvidenciaCaminho:
        linha += f"\n    print: {item.EvidenciaCaminho}"
    return linha


if __name__ == "__main__":
    sys.exit(main())
