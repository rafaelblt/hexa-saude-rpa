"""Uma execução do robô: percorre a fila e agenda cada paciente na tela."""

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from app.fila import ItemFila, ItemJaRemovido

log = logging.getLogger(__name__)


class StatusItem(StrEnum):
    SUCESSO = "SUCESSO"
    FALHA = "FALHA"
    IGNORADO = "IGNORADO"  # a consulta já estava agendada; o item só saiu da fila


class StatusExecucao(StrEnum):
    EM_ANDAMENTO = "EM_ANDAMENTO"
    SUCESSO = "SUCESSO"
    SUCESSO_PARCIAL = "SUCESSO_PARCIAL"
    FALHA = "FALHA"


@dataclass(frozen=True)
class ResultadoItem:
    ordem: int
    paciente: str
    status: StatusItem
    mensagem: str | None = None


class Fila(Protocol):
    def pendentes(self) -> list[ItemFila]: ...
    def remover(self, ordem: int) -> None: ...


class Robo(Protocol):
    def abrir_tela_de_agendamento(self) -> None: ...
    def ja_agendado(self, item: ItemFila) -> bool: ...
    def agendar(self, item: ItemFila) -> None: ...


def executar(fila: Fila, robo: Robo) -> list[ResultadoItem]:
    """Processa os pendentes. A fila é a fonte da verdade do que falta fazer."""
    itens = fila.pendentes()
    log.info("%d paciente(s) pendente(s) na fila", len(itens))
    return [processar_item(item, fila, robo) for item in itens]


def processar_item(item: ItemFila, fila: Fila, robo: Robo) -> ResultadoItem:
    log.info("Ordem %d: %s", item.ordem, item.paciente)
    try:
        status, mensagem = _agendar_e_tirar_da_fila(item, fila, robo)
    except Exception as erro:  # a falha num paciente não interrompe os demais
        log.exception("Ordem %d: FALHA", item.ordem)
        return ResultadoItem(item.ordem, item.paciente, StatusItem.FALHA, str(erro))
    log.info("Ordem %d: %s", item.ordem, status)
    return ResultadoItem(item.ordem, item.paciente, status, mensagem)


def status_da_execucao(resultados: list[ResultadoItem]) -> StatusExecucao:
    """SUCESSO sem falhas (fila vazia incluída), FALHA se tudo falhou, senão SUCESSO_PARCIAL."""
    falhas = sum(resultado.status == StatusItem.FALHA for resultado in resultados)
    if falhas == 0:
        return StatusExecucao.SUCESSO
    if falhas == len(resultados):
        return StatusExecucao.FALHA
    return StatusExecucao.SUCESSO_PARCIAL


def _agendar_e_tirar_da_fila(
    item: ItemFila, fila: Fila, robo: Robo
) -> tuple[StatusItem, str | None]:
    """O caminho de um paciente. Ele só sai da fila depois que a consulta está na tabela."""
    robo.abrir_tela_de_agendamento()
    if robo.ja_agendado(item):
        # Uma execução anterior agendou e parou antes de tirar o paciente da fila.
        _tirar_da_fila(fila, item)
        return StatusItem.IGNORADO, "a consulta já estava agendada"
    robo.agendar(item)
    _tirar_da_fila(fila, item)
    return StatusItem.SUCESSO, None


def _tirar_da_fila(fila: Fila, item: ItemFila) -> None:
    try:
        fila.remover(item.ordem)
    except ItemJaRemovido:
        log.warning("Ordem %d: já tinha saído da fila", item.ordem)
