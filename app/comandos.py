"""A linha de comando do robô: python -m app <comando>

- api: sobe a API e o agendador, como o uvicorn; o Swagger fica em /docs.
- executar: uma execução de verdade, que agenda os pendentes da fila.
- fila: os pacientes pendentes; com --todos, também os que já saíram.
- resetar: devolve os pacientes à fila, para testar de novo. Pede confirmação.
- execucoes: as últimas execuções do banco; com um IDExecucao, os pacientes dela.
- destravar: encerra a execução que ficou EM_ANDAMENTO depois que o processo
  parou sem registrar o fim. Pede confirmação.

Usa a mesma configuração do robô, lida do ambiente e do .env.
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

import uvicorn
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.banco import Execucao, ExecucaoItem, OrigemExecucao, StatusExecucao, abrir_banco
from app.config import Configuracao
from app.erros import FalhaDefinitiva, FalhaPassageira
from app.execucao import (
    ExecucaoEmAndamento,
    encerrar_execucao_presa,
    execucao_em_andamento,
    iniciar_execucao,
)
from app.fila import ClienteFila, ItemFila
from app.logs import caminho_do_log, configurar_logs
from app.plataforma import abrir_fila, rodar_na_plataforma
from app.servidor import criar_app


def main(argv: list[str] | None = None) -> int:
    argumentos = _argumentos()
    args = argumentos.parse_args(argv)
    if args.comando is None:
        argumentos.print_help()
        return 2
    if args.comando == "api":  # o servidor lê a configuração e configura os logs sozinho
        return subir_api(args.host, args.porta)

    configurar_logs()
    config = Configuracao()
    try:
        match args.comando:
            case "executar":
                return executar(config, args.janela)
            case "fila":
                with abrir_fila(config) as fila:
                    return mostrar_fila(fila, args.todos)
            case "resetar":
                with abrir_fila(config) as fila:
                    return resetar(fila, args.manter_agendamentos, args.sim)
            case "execucoes" if args.id is None:
                return listar_execucoes(abrir_banco(config.database_url), args.limite)
            case "execucoes":
                return detalhar_execucao(
                    abrir_banco(config.database_url), args.id, config.pasta_logs
                )
            case "destravar":
                return destravar(abrir_banco(config.database_url), config.pasta_logs, args.sim)
    except (FalhaDefinitiva, FalhaPassageira) as erro:  # a API da fila recusou ou não respondeu
        print(f"Erro: {erro}", file=sys.stderr)
        return 1


def _argumentos() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app",
        description="O robô de agendamento da Clínica Hexa Saúde, e o que ajuda a testá-lo.",
    )
    comandos = parser.add_subparsers(dest="comando", title="comandos")

    comando = comandos.add_parser(
        "api", help="sobe a API e o agendador, até o Ctrl+C; o Swagger fica em /docs"
    )
    comando.add_argument("--host", default="127.0.0.1", help="o endereço (padrão: 127.0.0.1)")
    comando.add_argument("--porta", type=int, default=8000, help="a porta (padrão: 8000)")

    comando = comandos.add_parser("executar", help="uma execução de verdade: agenda os pendentes")
    comando.add_argument(
        "--janela", action="store_true", help="abre o Chrome com janela, para acompanhar o robô"
    )

    comando = comandos.add_parser("fila", help="mostra os pacientes pendentes na fila")
    comando.add_argument(
        "--todos", action="store_true", help="mostra também os que já saíram da fila"
    )

    comando = comandos.add_parser(
        "resetar", help="devolve os pacientes à fila e apaga as consultas agendadas"
    )
    comando.add_argument(
        "--manter-agendamentos",
        action="store_true",
        help="mantém as consultas agendadas, para testar os pacientes IGNORADO",
    )
    comando.add_argument("-s", "--sim", action="store_true", help="não pede confirmação")

    comando = comandos.add_parser(
        "execucoes", help="as últimas execuções no banco; com um ID, os pacientes dela"
    )
    comando.add_argument("id", nargs="?", type=int, help="o IDExecucao a detalhar")
    comando.add_argument("-n", "--limite", type=int, default=10, help="quantas listar (padrão: 10)")

    comando = comandos.add_parser(
        "destravar", help="encerra a execução que ficou EM_ANDAMENTO sem um processo"
    )
    comando.add_argument("-s", "--sim", action="store_true", help="não pede confirmação")
    return parser


# ---------- os comandos ----------


def subir_api(host: str, porta: int) -> int:
    """O mesmo que uv run uvicorn app.servidor:criar_app --factory."""
    uvicorn.run(criar_app, factory=True, host=host, port=porta)
    return 0


def executar(config: Configuracao, janela: bool = False) -> int:
    """Uma execução de verdade: agenda os pendentes na plataforma e os tira da fila."""
    if janela:
        config = config.model_copy(update={"headless": False})
    sessoes = abrir_banco(config.database_url)
    try:
        # Pedida por alguém, como pela API: origem MANUAL.
        id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
    except ExecucaoEmAndamento as erro:
        # Sem o ID quando a que rodava terminou entre a recusa e a consulta.
        qual = f" (IDExecucao {erro.id_em_andamento})" if erro.id_em_andamento is not None else ""
        print(f"Execução recusada: {erro}{qual}. Tente de novo quando ela terminar.")
        print("Se nenhum robô está rodando, ela ficou presa: veja python -m app destravar")
        return 1
    execucao = rodar_na_plataforma(config, sessoes, id_execucao)
    _mostrar_execucao(execucao, config.pasta_logs)
    return 0 if execucao.Status == StatusExecucao.SUCESSO else 1


def mostrar_fila(fila: ClienteFila, todos: bool = False) -> int:
    pendentes = fila.pendentes()
    print(f"{len(pendentes)} paciente(s) pendente(s)")
    for item in pendentes:
        print(_linha_da_fila(item))
    if todos:
        removidos = fila.removidos()
        print(f"\n{len(removidos)} paciente(s) já fora da fila")
        for item in removidos:
            print(_linha_da_fila(item))
    return 0


def resetar(fila: ClienteFila, manter_agendamentos: bool = False, sim: bool = False) -> int:
    """O PUT .../resetar da plataforma. Pede confirmação, porque a entrega exige a
    fila vazia e, sem manter_agendamentos, ele apaga as consultas agendadas."""
    if manter_agendamentos:
        print(
            "Todos os pacientes voltam à fila, e as consultas agendadas ficam. Na próxima "
            "execução, o robô as acha na tabela e só tira os pacientes da fila (IGNORADO)."
        )
    else:
        print(
            "Todos os pacientes voltam à fila, e as consultas agendadas deste protocolo "
            "são APAGADAS da plataforma."
        )
    if not (sim or _confirmar("Resetar a fila?")):
        print("Nada mudou.")
        return 1
    pendentes = fila.resetar(manter_agendamentos)
    print(f"Fila resetada: {len(pendentes)} paciente(s) pendente(s).")
    return 0


def listar_execucoes(sessoes: sessionmaker[Session], limite: int = 10) -> int:
    """As últimas execuções, da mais nova para a mais antiga."""
    with sessoes() as sessao:
        ultimas = sessao.scalars(
            select(Execucao).order_by(Execucao.IDExecucao.desc()).limit(limite)
        ).all()
    if not ultimas:
        print("Nenhuma execução registrada.")
        return 0
    print(
        f"{'ID':>4}  {'Início':<19}  {'Origem':<8}  {'Status':<15}  Duração   Itens Sucesso Falha"
    )
    for e in ultimas:
        print(
            f"{e.IDExecucao:>4}  {_hora_local(e.IniciadoEm)}  {e.Origem:<8}  {e.Status:<15}"
            f"  {_duracao(e):>8}  {e.TotalItens:>5} {e.TotalSucesso:>7} {e.TotalFalha:>5}"
        )
    return 0


def detalhar_execucao(sessoes: sessionmaker[Session], id_execucao: int, pasta_logs: Path) -> int:
    with sessoes() as sessao:
        execucao = sessao.get(Execucao, id_execucao, options=[selectinload(Execucao.Itens)])
    if execucao is None:
        print(f"Execução {id_execucao} não encontrada.")
        return 1
    _mostrar_execucao(execucao, pasta_logs)
    return 0


def destravar(sessoes: sessionmaker[Session], pasta_logs: Path, sim: bool = False) -> int:
    """Encerra com FALHA a execução que ficou EM_ANDAMENTO e recusaria as próximas."""
    presa = execucao_em_andamento(sessoes)
    if presa is None:
        print("Nenhuma execução em andamento: nada a destravar.")
        return 0
    minutos = (datetime.now(UTC) - presa.IniciadoEm).total_seconds() / 60
    print(
        f"A execução {presa.IDExecucao} está EM_ANDAMENTO desde "
        f"{_hora_local(presa.IniciadoEm)}, há {minutos:.0f} min."
    )
    print(
        "Encerre só se nenhum robô estiver rodando: então o processo dela parou sem "
        "registrar o fim, e ela recusa as próximas execuções."
    )
    if not (sim or _confirmar("Encerrar a execução com FALHA?")):
        print("Nada mudou.")
        return 1
    execucao = encerrar_execucao_presa(
        sessoes,
        presa.IDExecucao,
        "encerrada à mão: o processo parou sem registrar o fim",
        pasta_logs,
    )
    if execucao is None:  # o robô ainda rodava e terminou enquanto a pergunta estava na tela
        print(f"A execução {presa.IDExecucao} terminou sozinha nesse meio-tempo. Nada mudou.")
        return 1
    _mostrar_execucao(execucao, pasta_logs)
    return 0


# ---------- o que os comandos usam ----------


def _confirmar(pergunta: str) -> bool:
    try:
        resposta = input(f"{pergunta} [s/N] ")
    except EOFError:  # sem ninguém para responder, como num pipe: na dúvida, não
        print()
        return False
    return resposta.strip().lower() in ("s", "sim")


def _linha_da_fila(item: ItemFila) -> str:
    return (
        f"{item.ordem:>2}  {item.data:%d/%m/%Y} {item.hora:%H:%M}  "
        f"{item.paciente} · {item.tipo_consulta} · {item.medico}"
    )


def _mostrar_execucao(execucao: Execucao, pasta_logs: Path) -> None:
    """Os pacientes, um por linha, e embaixo o resumo da execução."""
    for item in execucao.Itens:
        print(_linha_do_item(item))
    print(
        f"Execução {execucao.IDExecucao}: {execucao.Status} ({execucao.Origem}), "
        f"iniciada em {_hora_local(execucao.IniciadoEm)}, duração {_duracao(execucao)}"
    )
    if execucao.FinalizadoEm:  # os totais só são contados no fim
        print(
            f"  {execucao.TotalItens} paciente(s): {execucao.TotalSucesso} sucesso(s), "
            f"{execucao.TotalFalha} falha(s)"
        )
    if execucao.MensagemErro:
        print(f"  ({execucao.MensagemErro})")
    print(f"Log: {caminho_do_log(pasta_logs, execucao.IDExecucao)}")


def _linha_do_item(item: ExecucaoItem) -> str:
    """Ordem, status, tentativas e paciente; a mensagem e o print, se houver."""
    linha = f"{item.Ordem:>2}  {item.Status:<9} {item.Tentativas}x  {item.Paciente}"
    if item.MensagemErro:
        linha += f"  ({item.MensagemErro})"
    if item.EvidenciaCaminho:
        linha += f"\n    print: {item.EvidenciaCaminho}"
    return linha


def _hora_local(momento: datetime) -> str:
    """O banco guarda em UTC; a tela mostra no fuso da máquina."""
    return f"{momento.astimezone():%d/%m/%Y %H:%M:%S}"


def _duracao(execucao: Execucao) -> str:
    # Em andamento, ou encerrada depois que o processo parou: a duração não é conhecida.
    if execucao.DuracaoSegundos is None:
        return "—"
    return f"{execucao.DuracaoSegundos:.1f} s"
