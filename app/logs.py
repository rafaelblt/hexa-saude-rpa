"""Os logs do robô, como eventos.

Cada linha é um evento, com o IDExecucao e a Ordem do paciente, quando houver. No
console, ela é legível. No arquivo da execução, logs/execucao-<ID>.jsonl, é uma
linha de JSON, pronta para filtrar ou para ser lida por uma ferramenta de
monitoramento.

A execução e o paciente atuais ficam em variáveis de contexto, e um filtro do
logging os copia para cada linha: quem registra um log não precisa repassá-los, e
cada thread tem os seus.
"""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

from app.erros import primeira_linha

log = logging.getLogger(__name__)

_execucao_atual: ContextVar[int | None] = ContextVar("IDExecucao", default=None)
_ordem_atual: ContextVar[int | None] = ContextVar("Ordem", default=None)


def evento(nome: str, **dados) -> dict:
    """O `extra` de um log: o nome do evento e os seus dados, em PascalCase."""
    return {"Evento": nome, "Dados": dados}


def configurar_logs() -> None:
    """Os logs no console, legíveis, a partir de INFO."""
    console = logging.StreamHandler()
    console.addFilter(_Contexto())
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(Onde)s%(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[console])
    # O httpx registra cada URL que chama, e a URL da fila contém o protocolo.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # O Alembic conta como conecta, toda vez que o programa sobe. A migration
    # aplicada já vira o evento BancoMigrado, em app/banco.py.
    logging.getLogger("alembic").setLevel(logging.WARNING)


def caminho_do_log(pasta: Path, id_execucao: int) -> Path:
    return pasta / f"execucao-{id_execucao}.jsonl"


@contextmanager
def log_da_execucao(id_execucao: int, pasta: Path | None = None) -> Iterator[None]:
    """Marca os logs como desta execução. Com uma pasta, grava também os eventos
    dela, e só os dela, num arquivo próprio."""
    marca = _execucao_atual.set(id_execucao)
    arquivo = _abrir_arquivo(pasta, id_execucao) if pasta else None
    try:
        yield
    finally:
        if arquivo:
            logging.getLogger().removeHandler(arquivo)
            arquivo.close()
        _execucao_atual.reset(marca)


def _abrir_arquivo(pasta: Path, id_execucao: int) -> logging.Handler | None:
    """Liga o arquivo da execução aos logs. Se a pasta ou o arquivo não abrir (sem
    permissão, disco cheio), avisa e devolve None: os logs seguem só no console, e
    a execução ainda roda e registra o fim no banco."""
    try:
        pasta.mkdir(parents=True, exist_ok=True)
        arquivo = logging.FileHandler(caminho_do_log(pasta, id_execucao), encoding="utf-8")
    except OSError as erro:
        log.warning(
            "não deu para abrir o arquivo de log, os logs seguem só no console: %s",
            primeira_linha(str(erro)),
            extra=evento("ArquivoDeLogNaoAbriu"),
        )
        return None
    arquivo.addFilter(_Contexto())
    # Outras threads, como a da API, continuam registrando logs enquanto o robô roda.
    arquivo.addFilter(lambda registro: registro.IDExecucao == id_execucao)
    arquivo.setFormatter(_FormatoJson())
    logging.getLogger().addHandler(arquivo)
    return arquivo


@contextmanager
def log_do_paciente(ordem: int) -> Iterator[None]:
    """Marca os logs como deste paciente da fila."""
    marca = _ordem_atual.set(ordem)
    try:
        yield
    finally:
        _ordem_atual.reset(marca)


class _Contexto(logging.Filter):
    """Copia para a linha a execução e o paciente atuais. Não descarta nenhuma linha."""

    def filter(self, registro: logging.LogRecord) -> bool:
        registro.IDExecucao = _execucao_atual.get()
        registro.Ordem = _ordem_atual.get()
        partes = []
        if registro.IDExecucao is not None:
            partes.append(f"execução {registro.IDExecucao}")
        if registro.Ordem is not None:
            partes.append(f"ordem {registro.Ordem}")
        registro.Onde = f"[{' · '.join(partes)}] " if partes else ""
        return True


class _FormatoJson(logging.Formatter):
    """Uma linha de JSON por evento, com os mesmos campos sempre, e os dados do evento."""

    def format(self, registro: logging.LogRecord) -> str:
        linha = {
            "Hora": datetime.fromtimestamp(registro.created, UTC).isoformat(
                timespec="milliseconds"
            ),
            "Nivel": registro.levelname,
            "Modulo": registro.name,
            "IDExecucao": registro.IDExecucao,
            "Ordem": registro.Ordem,
            "Evento": getattr(registro, "Evento", None),
            "Mensagem": registro.getMessage(),
            **getattr(registro, "Dados", {}),
        }
        if registro.exc_info:
            linha["Traceback"] = self.formatException(registro.exc_info)
        # default=str: os enums e as datas viram texto.
        return json.dumps(linha, ensure_ascii=False, default=str)
