"""Uma execução do robô: percorre a fila, agenda cada paciente na tela e registra
tudo no banco."""

import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.banco import Execucao, ExecucaoItem, OrigemExecucao, StatusExecucao, StatusItem
from app.erros import FalhaDefinitiva, FalhaPassageira, primeira_linha
from app.fila import ItemFila, ItemJaRemovido
from app.logs import evento, log_da_execucao, log_do_paciente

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
    """Já há uma execução em andamento, e a nova foi recusada. O `id_em_andamento` é
    o IDExecucao da que está rodando, ou None se ela terminou antes da consulta."""

    def __init__(self, id_em_andamento: int | None):
        super().__init__("já há uma execução em andamento")
        self.id_em_andamento = id_em_andamento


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
        # O banco só diz que recusou; qual execução está rodando sai de outra
        # consulta. Se ela terminou nesse meio-tempo, o ID fica vazio.
        em_andamento = execucao_em_andamento(sessoes)
        id_em_andamento = None if em_andamento is None else em_andamento.IDExecucao
        raise ExecucaoEmAndamento(id_em_andamento) from None
    with log_da_execucao(execucao.IDExecucao):
        log.info("registrada, origem %s", origem, extra=evento("ExecucaoRegistrada", Origem=origem))
    return execucao.IDExecucao


def rodar_execucao(
    sessoes: sessionmaker[Session],
    id_execucao: int,
    fila: Fila,
    abrir_robo: AbrirRobo,
    tentativas: int = 1,
    pasta_logs: Path | None = None,
) -> Execucao:
    """Processa os pendentes e registra cada paciente assim que ele termina.

    A fila é a fonte da verdade do que falta fazer. O navegador só abre se houver
    pendentes. `tentativas` é o máximo de vezes que cada paciente é tentado; só as
    falhas passageiras ganham uma nova tentativa. Com `pasta_logs`, os eventos da
    execução vão também para um arquivo próprio, nessa pasta.

    A execução sempre termina registrada: com o status que sai dos pacientes, ou com
    FALHA e a mensagem, se a fila não respondeu, o navegador não abriu ou o processo
    foi interrompido. Devolve a execução com os itens.
    """
    with log_da_execucao(id_execucao, pasta_logs):
        try:
            if tentativas < 1:
                raise ValueError("tentativas deve ser pelo menos 1")
            itens = fila.pendentes()
            log.info(
                "%d paciente(s) pendente(s) na fila",
                len(itens),
                extra=evento("FilaLida", Pendentes=len(itens)),
            )
            if itens:
                with abrir_robo() as robo:
                    for item in itens:
                        resultado = processar_item(item, fila, robo, tentativas)
                        _registrar_item(sessoes, id_execucao, resultado)
        except (FalhaDefinitiva, FalhaPassageira) as erro:  # só a leitura da fila chega aqui
            return _finalizar(sessoes, id_execucao, f"não deu para ler a fila: {erro}")
        except Exception as erro:  # o navegador não abriu, ou um defeito fora dos pacientes
            log.exception("erro inesperado", extra=evento("ErroInesperado"))
            return _finalizar(sessoes, id_execucao, f"erro inesperado: {_resumo(erro)}")
        except BaseException:  # Ctrl+C ou o processo sendo encerrado: registra e deixa sair
            _finalizar(sessoes, id_execucao, "execução interrompida")
            raise
        return _finalizar(sessoes, id_execucao)


def execucao_em_andamento(sessoes: sessionmaker[Session]) -> Execucao | None:
    """A execução EM_ANDAMENTO, se houver. O banco garante que é no máximo uma."""
    with sessoes() as sessao:
        em_andamento = select(Execucao).where(Execucao.Status == StatusExecucao.EM_ANDAMENTO)
        return sessao.scalars(em_andamento).one_or_none()


def encerrar_execucao_presa(
    sessoes: sessionmaker[Session], id_execucao: int, motivo: str, pasta_logs: Path | None = None
) -> Execucao | None:
    """Fecha com FALHA, e o motivo, uma execução que ficou EM_ANDAMENTO porque o
    processo parou sem registrar o fim (kill, queda de energia). Sem isso, a regra
    de uma execução por vez recusaria todas as próximas.

    Os pacientes já registrados entram nos totais. A DuracaoSegundos fica vazia,
    porque não se sabe quando o processo parou. Só para quando nenhum robô está
    rodando: quem decide é quem chama. Se a execução terminou nesse meio-tempo, não
    mexe nela e devolve None, para não trocar o status verdadeiro por FALHA.
    """
    ainda_presa = execucao_em_andamento(sessoes)
    if ainda_presa is None or ainda_presa.IDExecucao != id_execucao:
        return None
    with log_da_execucao(id_execucao, pasta_logs):
        return _finalizar(sessoes, id_execucao, motivo, duracao_conhecida=False)


def processar_item(item: ItemFila, fila: Fila, robo: Robo, tentativas: int) -> ResultadoItem:
    """Um paciente, com as novas tentativas. Termina sempre num único evento
    PacienteConcluido, com o status, as tentativas e a duração."""
    with log_do_paciente(item.ordem):
        log.info(
            "começando: %s", item.paciente, extra=evento("PacienteIniciado", Paciente=item.paciente)
        )
        paciente = _Paciente(item, fila, robo)
        for tentativa in range(1, tentativas + 1):
            try:
                status, mensagem = paciente.agendar_e_tirar_da_fila()
            except FalhaPassageira as erro:
                if tentativa < tentativas:
                    log.warning(
                        "a tentativa %d de %d falhou, tentando de novo: %s",
                        tentativa,
                        tentativas,
                        _resumo(erro),
                        extra=evento(
                            "TentativaFalhou", Tentativa=tentativa, MensagemErro=_resumo(erro)
                        ),
                    )
                    continue
                return paciente.falhou(tentativa, erro, f"FALHA em {tentativa} tentativa(s)")
            except FalhaDefinitiva as erro:
                return paciente.falhou(tentativa, erro, "FALHA, sem nova tentativa")
            except Exception as erro:  # a falha num paciente não interrompe os demais
                return paciente.falhou(tentativa, erro, "FALHA inesperada", com_traceback=True)
            return paciente.concluiu(status, tentativa, mensagem)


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
        self.inicio = time.monotonic()

    def agendar_e_tirar_da_fila(self) -> tuple[StatusItem, str | None]:
        """Ele só sai da fila depois que a consulta está na tabela."""
        self.robo.abrir_tela_de_agendamento()
        if self.robo.ja_agendado(self.item):
            _tirar_da_fila(self.fila, self.item)
            if self.tentou_agendar:
                # Uma tentativa anterior confirmou, e a falha veio depois.
                log.info(
                    "a tentativa anterior já tinha agendado",
                    extra=evento("AgendadoNaTentativaAnterior"),
                )
                return StatusItem.SUCESSO, None
            # Uma execução anterior agendou e parou antes de tirar o paciente da fila.
            return StatusItem.IGNORADO, "a consulta já estava agendada"
        self.tentou_agendar = True
        self.robo.agendar(self.item)
        _tirar_da_fila(self.fila, self.item)
        return StatusItem.SUCESSO, None

    def concluiu(
        self, status: StatusItem, tentativas: int, mensagem: str | None = None
    ) -> ResultadoItem:
        detalhe = f": {mensagem}" if mensagem else ""
        log.info(
            "%s em %d tentativa(s)%s",
            status,
            tentativas,
            detalhe,
            extra=self._conclusao(status, tentativas),
        )
        return ResultadoItem(self.item.ordem, self.item.paciente, status, tentativas, mensagem)

    def falhou(
        self, tentativas: int, erro: Exception, resumo: str, com_traceback: bool = False
    ) -> ResultadoItem:
        """Registra a falha numa linha, com o print da tela. O traceback só vai nas
        inesperadas, que são defeitos do robô; nas previstas, a mensagem basta."""
        evidencia = self.robo.capturar_tela(f"ordem-{self.item.ordem}")
        mensagem = _resumo(erro)
        log.error(
            "%s: %s (print: %s)",
            resumo,
            mensagem,
            evidencia or "não salvo",
            exc_info=erro if com_traceback else None,
            extra=self._conclusao(
                StatusItem.FALHA, tentativas, MensagemErro=mensagem, EvidenciaCaminho=evidencia
            ),
        )
        return ResultadoItem(
            self.item.ordem, self.item.paciente, StatusItem.FALHA, tentativas, mensagem, evidencia
        )

    def _conclusao(self, status: StatusItem, tentativas: int, **dados) -> dict:
        """O evento PacienteConcluido, que fecha o paciente, com ou sem falha."""
        return evento(
            "PacienteConcluido",
            Status=status,
            Tentativas=tentativas,
            DuracaoSegundos=round(time.monotonic() - self.inicio, 3),
            **dados,
        )


def _tirar_da_fila(fila: Fila, item: ItemFila) -> None:
    try:
        fila.remover(item.ordem)
    except ItemJaRemovido:
        log.warning("já tinha saído da fila", extra=evento("JaSaiuDaFila"))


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
    sessoes: sessionmaker[Session],
    id_execucao: int,
    mensagem_erro: str | None = None,
    duracao_conhecida: bool = True,
) -> Execucao:
    """Fecha a execução com a duração, os totais e o status, contados nos itens gravados.

    Com mensagem de erro, a execução não chegou ao fim, e o status é FALHA. Sem
    duracao_conhecida, a DuracaoSegundos fica vazia: o processo parou em algum
    momento que ninguém registrou, e o tempo até agora não é a duração dela.
    """
    with sessoes.begin() as sessao:
        # Os itens vêm junto, para a execução poder ser lida depois que a sessão fecha.
        execucao = sessao.get(Execucao, id_execucao, options=[selectinload(Execucao.Itens)])
        status_dos_itens = [item.Status for item in execucao.Itens]
        execucao.FinalizadoEm = _agora()
        execucao.DuracaoSegundos = (
            (execucao.FinalizadoEm - execucao.IniciadoEm).total_seconds()
            if duracao_conhecida
            else None
        )
        execucao.TotalItens = len(status_dos_itens)
        execucao.TotalSucesso = status_dos_itens.count(StatusItem.SUCESSO)
        execucao.TotalFalha = status_dos_itens.count(StatusItem.FALHA)
        if mensagem_erro:
            execucao.Status = StatusExecucao.FALHA
        else:
            execucao.Status = status_da_execucao(status_dos_itens)
        execucao.MensagemErro = mensagem_erro

    log.log(
        logging.ERROR if mensagem_erro else logging.INFO,
        "%s em %s; %d paciente(s), %d sucesso(s), %d falha(s)%s",
        execucao.Status,
        "duração desconhecida"
        if execucao.DuracaoSegundos is None
        else f"{execucao.DuracaoSegundos:.1f} s",
        execucao.TotalItens,
        execucao.TotalSucesso,
        execucao.TotalFalha,
        f": {mensagem_erro}" if mensagem_erro else "",
        extra=evento(
            "ExecucaoFinalizada",
            Origem=execucao.Origem,
            Status=execucao.Status,
            DuracaoSegundos=execucao.DuracaoSegundos,
            TotalItens=execucao.TotalItens,
            TotalSucesso=execucao.TotalSucesso,
            TotalFalha=execucao.TotalFalha,
            MensagemErro=mensagem_erro,
        ),
    )
    return execucao


def _resumo(erro: Exception) -> str:
    """A primeira linha do erro, que vai para a MensagemErro; o detalhe fica no traceback."""
    return primeira_linha(str(erro)) or type(erro).__name__


def _agora() -> datetime:
    return datetime.now(UTC)
