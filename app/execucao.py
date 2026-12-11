"""Uma execução do robô: percorre a fila, agenda cada paciente na tela e registra
tudo no banco."""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.banco import Execucao, ExecucaoItem, OrigemExecucao, StatusExecucao, StatusItem
from app.erros import FalhaDefinitiva, FalhaPassageira
from app.fila import ItemFila, ItemJaRemovido

log = logging.getLogger(__name__)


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


# Abre o navegador e entrega o robô; ao sair do `with`, fecha o navegador.
AbrirRobo = Callable[[], AbstractContextManager[Robo]]


class ExecucaoEmAndamento(Exception):
    """Já há uma execução em andamento, e a nova foi recusada."""


def iniciar_execucao(sessoes: sessionmaker[Session], origem: OrigemExecucao) -> int:
    """Registra uma execução EM_ANDAMENTO e devolve o IDExecucao.

    Uma execução por vez: se já houver uma em andamento, o banco recusa a nova, pelo
    índice UmaExecucaoEmAndamento, e ela não é registrada.
    """
    execucao = Execucao(Origem=origem, Status=StatusExecucao.EM_ANDAMENTO, IniciadoEm=_agora())
    try:
        with sessoes.begin() as sessao:
            sessao.add(execucao)
    except IntegrityError:  # o único jeito de este insert violar uma regra do banco
        raise ExecucaoEmAndamento("já há uma execução em andamento") from None
    log.info("Execução %d: iniciada, origem %s", execucao.IDExecucao, origem)
    return execucao.IDExecucao


def rodar_execucao(
    sessoes: sessionmaker[Session],
    id_execucao: int,
    fila: Fila,
    abrir_robo: AbrirRobo,
    tentativas: int = 1,
) -> Execucao:
    """Processa os pendentes e registra cada paciente assim que ele termina.

    A fila é a fonte da verdade do que falta fazer. O navegador só abre se houver
    pendentes. `tentativas` é o máximo de vezes que cada paciente é tentado; só as
    falhas passageiras ganham uma nova tentativa.

    A execução sempre termina registrada: com o status que sai dos pacientes, ou com
    FALHA e a mensagem, se a fila não respondeu, o navegador não abriu ou o processo
    foi interrompido. Devolve a execução com os itens.
    """
    try:
        if tentativas < 1:
            raise ValueError("tentativas deve ser pelo menos 1")
        itens = fila.pendentes()
        log.info("Execução %d: %d paciente(s) pendente(s) na fila", id_execucao, len(itens))
        if itens:
            with abrir_robo() as robo:
                for item in itens:
                    resultado = processar_item(item, fila, robo, tentativas)
                    _registrar_item(sessoes, id_execucao, resultado)
    except (FalhaDefinitiva, FalhaPassageira) as erro:  # só a leitura da fila chega aqui
        return _finalizar(sessoes, id_execucao, f"não deu para ler a fila: {erro}")
    except Exception as erro:  # o navegador não abriu, ou um defeito fora dos pacientes
        log.exception("Execução %d: erro inesperado", id_execucao)
        return _finalizar(sessoes, id_execucao, f"erro inesperado: {erro}")
    except BaseException:  # Ctrl+C ou o processo sendo encerrado: registra e deixa sair
        _finalizar(sessoes, id_execucao, "execução interrompida")
        raise
    return _finalizar(sessoes, id_execucao)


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


def status_da_execucao(status_dos_itens: list[StatusItem]) -> StatusExecucao:
    """SUCESSO sem falhas (fila vazia incluída), FALHA se tudo falhou, senão SUCESSO_PARCIAL."""
    falhas = status_dos_itens.count(StatusItem.FALHA)
    if falhas == 0:
        return StatusExecucao.SUCESSO
    if falhas == len(status_dos_itens):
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


def _registrar_item(sessoes: sessionmaker[Session], id_execucao: int, r: ResultadoItem) -> None:
    """Grava o paciente assim que ele termina: se a execução cair depois, ele fica."""
    with sessoes.begin() as sessao:
        sessao.add(
            ExecucaoItem(
                IDExecucao=id_execucao,
                Ordem=r.ordem,
                Paciente=r.paciente,
                Status=r.status,
                Tentativas=r.tentativas,
                MensagemErro=r.mensagem,
                EvidenciaCaminho=r.evidencia,
                ProcessadoEm=_agora(),
            )
        )


def _finalizar(
    sessoes: sessionmaker[Session], id_execucao: int, mensagem_erro: str | None = None
) -> Execucao:
    """Fecha a execução com a duração, os totais e o status, contados nos itens gravados.

    Com mensagem de erro, a execução não chegou ao fim, e o status é FALHA.
    """
    with sessoes.begin() as sessao:
        # Os itens vêm junto, para a execução poder ser lida depois que a sessão fecha.
        execucao = sessao.get(Execucao, id_execucao, options=[selectinload(Execucao.Itens)])
        status_dos_itens = [item.Status for item in execucao.Itens]
        execucao.FinalizadoEm = _agora()
        execucao.DuracaoSegundos = (execucao.FinalizadoEm - execucao.IniciadoEm).total_seconds()
        execucao.TotalItens = len(status_dos_itens)
        execucao.TotalSucesso = status_dos_itens.count(StatusItem.SUCESSO)
        execucao.TotalFalha = status_dos_itens.count(StatusItem.FALHA)
        if mensagem_erro:
            execucao.Status = StatusExecucao.FALHA
        else:
            execucao.Status = status_da_execucao(status_dos_itens)
        execucao.MensagemErro = mensagem_erro

    if mensagem_erro:
        log.error("Execução %d: FALHA: %s", id_execucao, mensagem_erro)
    log.info(
        "Execução %d: %s em %.1f s; %d paciente(s), %d sucesso(s), %d falha(s)",
        id_execucao,
        execucao.Status,
        execucao.DuracaoSegundos,
        execucao.TotalItens,
        execucao.TotalSucesso,
        execucao.TotalFalha,
    )
    return execucao


def _agora() -> datetime:
    return datetime.now(UTC)
