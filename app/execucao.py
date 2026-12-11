"""Uma execução do robô: percorre a fila e agenda cada paciente na tela."""

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from app.erros import FalhaDefinitiva, FalhaPassageira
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
    tentativas: int
    mensagem: str | None = None
    evidencia: str | None = None  # o print da tela, quando o paciente falha


class Fila(Protocol):
    def pendentes(self) -> list[ItemFila]: ...
    def remover(self, ordem: int) -> None: ...


class Robo(Protocol):
    def abrir_tela_de_agendamento(self) -> None: ...
    def ja_agendado(self, item: ItemFila) -> bool: ...
    def agendar(self, item: ItemFila) -> None: ...
    def capturar_tela(self, nome: str) -> str | None: ...


def executar(fila: Fila, robo: Robo, tentativas: int = 1) -> list[ResultadoItem]:
    """Processa os pendentes. A fila é a fonte da verdade do que falta fazer.

    `tentativas` é o máximo de vezes que cada paciente é tentado; só as falhas
    passageiras ganham uma nova tentativa.
    """
    if tentativas < 1:
        raise ValueError("tentativas deve ser pelo menos 1")
    itens = fila.pendentes()
    log.info("%d paciente(s) pendente(s) na fila", len(itens))
    return [processar_item(item, fila, robo, tentativas) for item in itens]


def processar_item(item: ItemFila, fila: Fila, robo: Robo, tentativas: int) -> ResultadoItem:
    log.info("Ordem %d: %s", item.ordem, item.paciente)
    paciente = _Paciente(item, fila, robo)
    for tentativa in range(1, tentativas + 1):
        try:
            status, mensagem = paciente.agendar_e_tirar_da_fila()
        except FalhaPassageira as erro:
            if tentativa < tentativas:
                log.warning(
                    "Ordem %d: a tentativa %d de %d falhou, tentando de novo: %s",
                    item.ordem,
                    tentativa,
                    tentativas,
                    erro,
                )
                continue
            return _falhou(item, robo, tentativa, erro, f"FALHA em {tentativa} tentativa(s)")
        except FalhaDefinitiva as erro:
            return _falhou(item, robo, tentativa, erro, "FALHA, sem nova tentativa")
        except Exception as erro:  # a falha num paciente não interrompe os demais
            return _falhou(item, robo, tentativa, erro, "FALHA inesperada", com_traceback=True)
        log.info("Ordem %d: %s", item.ordem, status)
        return ResultadoItem(item.ordem, item.paciente, status, tentativa, mensagem)


def status_da_execucao(resultados: list[ResultadoItem]) -> StatusExecucao:
    """SUCESSO sem falhas (fila vazia incluída), FALHA se tudo falhou, senão SUCESSO_PARCIAL."""
    falhas = sum(resultado.status == StatusItem.FALHA for resultado in resultados)
    if falhas == 0:
        return StatusExecucao.SUCESSO
    if falhas == len(resultados):
        return StatusExecucao.FALHA
    return StatusExecucao.SUCESSO_PARCIAL


class _Paciente:
    """O caminho de um paciente. Pode ser repetido com segurança: cada tentativa
    recomeça da tela e confere a tabela antes de agendar, então nunca agenda duas vezes.
    """

    def __init__(self, item: ItemFila, fila: Fila, robo: Robo):
        self.item = item
        self.fila = fila
        self.robo = robo
        self.tentou_agendar = False

    def agendar_e_tirar_da_fila(self) -> tuple[StatusItem, str | None]:
        """Ele só sai da fila depois que a consulta está na tabela."""
        self.robo.abrir_tela_de_agendamento()
        if self.robo.ja_agendado(self.item):
            _tirar_da_fila(self.fila, self.item)
            if self.tentou_agendar:
                # Uma tentativa anterior confirmou, e a falha veio depois.
                log.info("Ordem %d: a tentativa anterior já tinha agendado", self.item.ordem)
                return StatusItem.SUCESSO, None
            # Uma execução anterior agendou e parou antes de tirar o paciente da fila.
            return StatusItem.IGNORADO, "a consulta já estava agendada"
        self.tentou_agendar = True
        self.robo.agendar(self.item)
        _tirar_da_fila(self.fila, self.item)
        return StatusItem.SUCESSO, None


def _falhou(
    item: ItemFila,
    robo: Robo,
    tentativas: int,
    erro: Exception,
    resumo: str,
    com_traceback: bool = False,
) -> ResultadoItem:
    """Registra a falha numa linha, com o print da tela. O traceback só vai nas
    inesperadas, que são defeitos do robô; nas previstas, a mensagem basta."""
    evidencia = robo.capturar_tela(f"ordem-{item.ordem}")
    log.error(
        "Ordem %d: %s: %s (print: %s)",
        item.ordem,
        resumo,
        erro,
        evidencia or "não salvo",
        exc_info=erro if com_traceback else None,
    )
    return ResultadoItem(
        item.ordem, item.paciente, StatusItem.FALHA, tentativas, str(erro), evidencia
    )


def _tirar_da_fila(fila: Fila, item: ItemFila) -> None:
    try:
        fila.remover(item.ordem)
    except ItemJaRemovido:
        log.warning("Ordem %d: já tinha saído da fila", item.ordem)
