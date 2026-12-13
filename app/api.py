"""A API de orquestração: dispara o robô e mostra as execuções e as métricas.

Os contratos seguem o enunciado, em PascalCase, e os erros vêm como
{"Mensagem": "..."}, no mesmo formato da API da plataforma; o 422 traz também os
Erros, um por parâmetro, como o dela. A API não conhece a
tela: recebe pronta a função que roda uma execução, e por isso é testada com um
robô falso. Quem monta as peças de verdade é o app/servidor.py.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from enum import StrEnum
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import InstrumentedAttribute, Session, selectinload, sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.banco import Execucao, ExecucaoItem, OrigemExecucao, StatusExecucao, StatusItem
from app.erros import primeira_linha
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


class Metricas(Contrato):
    """O resumo de todas as execuções registradas."""

    TotalExecucoes: int
    ExecucoesPorStatus: dict[StatusExecucao, int] = Field(
        description="Quantas execuções há em cada status. Os quatro status vêm sempre, "
        "com 0 quando não há nenhuma."
    )
    ExecucoesPorOrigem: dict[OrigemExecucao, int] = Field(
        description="Quantas execuções há de cada origem: MANUAL (a API ou a linha de "
        "comando) e AGENDADA (o agendador). As duas vêm sempre, com 0 quando não há nenhuma."
    )
    TotalItensSucesso: int
    TotalItensFalha: int
    TotalItensIgnorados: int = Field(
        description="Pacientes que já estavam agendados na tela e só saíram da fila"
    )
    TaxaSucesso: float | None = Field(
        description="Percentual de sucesso entre os pacientes que o robô tentou agendar: "
        "sucesso / (sucesso + falha) × 100. Os ignorados ficam fora. "
        "Vazia se nenhum paciente foi tentado."
    )
    DuracaoMediaSegundos: float | None = Field(
        description="Média das execuções terminadas, com duração conhecida"
    )
    UltimaExecucao: ExecucaoResumo | None
    ProximaExecucao: datetime | None = Field(
        description="Quando o agendador roda o robô de novo, em UTC"
    )


class Erro(Contrato):
    Mensagem: str


class ErroCampo(Contrato):
    """Um parâmetro recusado e o motivo."""

    Campo: str
    Mensagem: str


class ErroValidacao(Erro):
    """O 422, com os mesmos nomes da plataforma: os parâmetros recusados, um a um,
    e a Mensagem do primeiro deles."""

    Erros: list[ErroCampo]


class Recusa(Erro):
    """O POST recusado porque já há uma execução em andamento."""

    IDExecucaoEmAndamento: int | None = Field(
        description="A execução que está rodando, para acompanhar em GET /execucoes/{IDExecucao}. "
        "Vazio se ela terminou entre a recusa e a consulta: então, basta disparar de novo."
    )


class Saude(Contrato):
    Status: Literal["OK"]


# ---------- a API ----------


def criar_api(
    sessoes: sessionmaker[Session],
    rodar: Callable[[int], object],
    proxima_execucao: Callable[[], datetime | None] | None = None,
    ciclo_de_vida: Callable[[FastAPI], AbstractAsyncContextManager[None]] | None = None,
) -> FastAPI:
    """A API, ligada ao banco das execuções e a `rodar`, que recebe o IDExecucao de
    uma execução já registrada e roda o robô nela até o fim. A `proxima_execucao`
    diz quando o agendador roda de novo; o `ciclo_de_vida`, se houver, roda ao subir
    e ao parar a API."""
    api = FastAPI(
        title="Hexa Saúde RPA",
        description="Dispara o robô de agendamento e mostra as execuções e as métricas.",
        lifespan=ciclo_de_vida,
    )

    @api.exception_handler(StarletteHTTPException)
    async def erro_no_formato_da_plataforma(request: Request, erro: StarletteHTTPException):
        return JSONResponse({"Mensagem": erro.detail}, erro.status_code, headers=erro.headers)

    @api.exception_handler(RequestValidationError)
    async def validacao_no_formato_da_plataforma(request: Request, erro: RequestValidationError):
        # Um parâmetro inválido, como ?Limite=0. O motivo é o do Pydantic, em
        # inglês, como na plataforma.
        erros = [ErroCampo(Campo=str(e["loc"][-1]), Mensagem=e["msg"]) for e in erro.errors()]
        validacao = ErroValidacao(Mensagem=erros[0].Mensagem, Erros=erros)
        return JSONResponse(validacao.model_dump(), 422)

    @api.exception_handler(Exception)
    async def erro_inesperado(request: Request, erro: Exception):
        # Um defeito. A resposta não leva o texto da exceção, que pode trazer
        # detalhes do banco; o Starlette relança a exceção depois de responder, e
        # o traceback vai para o log do uvicorn.
        return JSONResponse({"Mensagem": "Erro interno; o detalhe está no log da API"}, 500)

    # Fora do Swagger: não é uma rota do enunciado, só leva quem abre o endereço da
    # API no navegador até a documentação, em vez de um 404.
    @api.get("/", include_in_schema=False)
    def ir_para_a_documentacao() -> RedirectResponse:
        return RedirectResponse("/docs")

    @api.post(
        "/execucoes",
        status_code=202,
        summary="Dispara uma execução do robô",
        responses={409: {"model": Recusa, "description": "Já há uma execução em andamento"}},
    )
    def disparar_execucao(tarefas: BackgroundTasks) -> ExecucaoDisparada:
        """Registra a execução, com Origem MANUAL, e responde na hora com o IDExecucao.
        O robô roda depois da resposta, numa thread; o andamento aparece em
        GET /execucoes/{IDExecucao}."""
        try:
            id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
        except ExecucaoEmAndamento as erro:
            # Uma resposta pronta, e não o HTTPException, que só leva a Mensagem.
            recusa = Recusa(
                Mensagem=f"Execução recusada: {erro}", IDExecucaoEmAndamento=erro.id_em_andamento
            )
            return JSONResponse(recusa.model_dump(), 409)
        # O FastAPI roda a tarefa depois de enviar a resposta; como `rodar` não é
        # async, ela vai para uma thread, e a API continua atendendo.
        tarefas.add_task(rodar, id_execucao)
        return ExecucaoDisparada(IDExecucao=id_execucao, Status=StatusExecucao.EM_ANDAMENTO)

    @api.get(
        "/execucoes",
        summary="O histórico de execuções, da mais nova para a mais antiga",
        responses={422: {"model": ErroValidacao, "description": "Parâmetro inválido"}},
    )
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
        responses={
            404: {"model": Erro},
            422: {"model": ErroValidacao, "description": "Parâmetro inválido"},
        },
    )
    def detalhar_execucao(IDExecucao: int) -> ExecucaoDetalhe:
        with sessoes() as sessao:
            execucao = sessao.get(Execucao, IDExecucao, options=[selectinload(Execucao.Itens)])
            if execucao is None:
                raise HTTPException(404, f"Execução {IDExecucao} não encontrada")
            return ExecucaoDetalhe.model_validate(execucao)

    @api.get("/metricas", summary="O resumo das execuções e a próxima execução agendada")
    def mostrar_metricas() -> Metricas:
        with sessoes() as sessao:
            return calcular_metricas(sessao, proxima_execucao() if proxima_execucao else None)

    @api.get(
        "/saude",
        summary="Se a API está no ar e o banco responde",
        responses={503: {"model": Erro, "description": "O banco não respondeu"}},
    )
    def verificar_saude() -> Saude:
        """Um SELECT 1 no banco, e nada mais: não toca o robô, a fila nem a
        plataforma. É a rota que o healthcheck do compose chama."""
        try:
            with sessoes() as sessao:
                sessao.execute(text("SELECT 1"))
        except SQLAlchemyError as erro:
            mensagem = f"O banco não respondeu: {primeira_linha(str(erro))}"
            raise HTTPException(503, mensagem) from None
        return Saude(Status="OK")

    return api


def calcular_metricas(sessao: Session, proxima_execucao: datetime | None) -> Metricas:
    """As métricas, contadas no banco: as execuções e os pacientes de todas elas."""
    execucoes_por_status = _contar_por(sessao, Execucao.Status, StatusExecucao)
    itens_por_status = _contar_por(sessao, ExecucaoItem.Status, StatusItem)
    sucesso = itens_por_status[StatusItem.SUCESSO]
    falha = itens_por_status[StatusItem.FALHA]
    # O AVG do banco ignora as durações vazias: em andamento ou interrompidas.
    duracao_media = sessao.scalar(select(func.avg(Execucao.DuracaoSegundos)))
    ultima = sessao.scalars(select(Execucao).order_by(Execucao.IDExecucao.desc()).limit(1)).first()
    return Metricas(
        # A soma da mesma contagem: o total nunca diverge dos status.
        TotalExecucoes=sum(execucoes_por_status.values()),
        ExecucoesPorStatus=execucoes_por_status,
        ExecucoesPorOrigem=_contar_por(sessao, Execucao.Origem, OrigemExecucao),
        TotalItensSucesso=sucesso,
        TotalItensFalha=falha,
        TotalItensIgnorados=itens_por_status[StatusItem.IGNORADO],
        TaxaSucesso=round(100 * sucesso / (sucesso + falha), 1) if sucesso + falha else None,
        DuracaoMediaSegundos=None if duracao_media is None else round(duracao_media, 1),
        UltimaExecucao=None if ultima is None else ExecucaoResumo.model_validate(ultima),
        ProximaExecucao=proxima_execucao,
    )


def _contar_por(
    sessao: Session, coluna: InstrumentedAttribute, valores: type[StrEnum]
) -> dict[StrEnum, int]:
    """Quantas linhas há com cada valor da coluna. O GROUP BY só traz os valores que
    aparecem no banco; os outros da enumeração entram com 0."""
    contagem = dict(sessao.execute(select(coluna, func.count()).group_by(coluna)).all())
    return {valor: contagem.get(valor, 0) for valor in valores}
