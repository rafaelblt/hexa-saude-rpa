"""A API de orquestração: dispara o robô e mostra as execuções e as métricas.

Os contratos seguem o enunciado, em PascalCase, e os erros vêm como
{"Mensagem": "..."}, no mesmo formato da API da plataforma. A API não conhece a
tela: recebe pronta a função que roda uma execução, e por isso é testada com um
robô falso. Quem monta as peças de verdade é o app/servidor.py.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.banco import Execucao, OrigemExecucao, StatusExecucao, StatusItem
from app.execucao import ExecucaoEmAndamento, iniciar_execucao

# ---------- os contratos ----------


class Contrato(BaseModel):
    # Lidos direto dos objetos do banco, que já têm os mesmos nomes.
    model_config = ConfigDict(from_attributes=True)


class ExecucaoResumo(Contrato):
    """Uma execução, sem os pacientes."""

    IDExecucao: int
    Origem: OrigemExecucao
    Status: StatusExecucao
    IniciadoEm: datetime
    FinalizadoEm: datetime | None
    DuracaoSegundos: float | None
    TotalItens: int
    TotalSucesso: int
    TotalFalha: int
    MensagemErro: str | None


class ItemProcessado(Contrato):
    """O resultado de um paciente da fila dentro da execução."""

    IDExecucaoItem: int
    Ordem: int
    Paciente: str
    Status: StatusItem
    Tentativas: int
    MensagemErro: str | None
    EvidenciaCaminho: str | None
    ProcessadoEm: datetime


class ExecucaoDetalhe(ExecucaoResumo):
    """Uma execução, com os pacientes processados, na ordem da fila."""

    Itens: list[ItemProcessado]


class ExecucaoDisparada(Contrato):
    """A execução registrada pelo POST, que o robô ainda vai rodar."""

    IDExecucao: int
    Status: StatusExecucao


class Erro(Contrato):
    Mensagem: str


# ---------- a API ----------


def criar_api(
    sessoes: sessionmaker[Session],
    rodar: Callable[[int], object],
    ciclo_de_vida: Callable[[FastAPI], AbstractAsyncContextManager[None]] | None = None,
) -> FastAPI:
    """A API, ligada ao banco das execuções e a `rodar`, que recebe o IDExecucao de
    uma execução já registrada e roda o robô nela até o fim. O `ciclo_de_vida`, se
    houver, roda ao subir e ao parar a API."""
    api = FastAPI(
        title="Hexa Saúde RPA",
        description="Dispara o robô de agendamento e mostra as execuções e as métricas.",
        lifespan=ciclo_de_vida,
    )

    @api.exception_handler(StarletteHTTPException)
    async def erro_no_formato_da_plataforma(request: Request, erro: StarletteHTTPException):
        return JSONResponse({"Mensagem": erro.detail}, erro.status_code, headers=erro.headers)

    @api.post(
        "/execucoes",
        status_code=202,
        summary="Dispara uma execução do robô",
        responses={409: {"model": Erro, "description": "Já há uma execução em andamento"}},
    )
    def disparar_execucao(tarefas: BackgroundTasks) -> ExecucaoDisparada:
        """Registra a execução, com Origem MANUAL, e responde na hora com o IDExecucao.
        O robô roda depois da resposta, numa thread; o andamento aparece em
        GET /execucoes/{IDExecucao}."""
        try:
            id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
        except ExecucaoEmAndamento as erro:
            raise HTTPException(409, f"Execução recusada: {erro}") from None
        # O FastAPI roda a tarefa depois de enviar a resposta; como `rodar` não é
        # async, ela vai para uma thread, e a API continua atendendo.
        tarefas.add_task(rodar, id_execucao)
        return ExecucaoDisparada(IDExecucao=id_execucao, Status=StatusExecucao.EM_ANDAMENTO)

    @api.get("/execucoes", summary="O histórico de execuções, da mais nova para a mais antiga")
    def listar_execucoes(
        Limite: int = Query(50, ge=1, le=500, description="Quantas execuções devolver"),
    ) -> list[ExecucaoResumo]:
        with sessoes() as sessao:
            ultimas = sessao.scalars(
                select(Execucao).order_by(Execucao.IDExecucao.desc()).limit(Limite)
            )
            return [ExecucaoResumo.model_validate(execucao) for execucao in ultimas]

    @api.get(
        "/execucoes/{IDExecucao}",
        summary="Uma execução, com os pacientes processados",
        responses={404: {"model": Erro}},
    )
    def detalhar_execucao(IDExecucao: int) -> ExecucaoDetalhe:
        with sessoes() as sessao:
            execucao = sessao.get(Execucao, IDExecucao, options=[selectinload(Execucao.Itens)])
            if execucao is None:
                raise HTTPException(404, f"Execução {IDExecucao} não encontrada")
            return ExecucaoDetalhe.model_validate(execucao)

    return api
