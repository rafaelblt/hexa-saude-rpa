"""Liga a execução à plataforma de verdade: a fila pela API e o robô no Chrome.

A execução (app/execucao.py) recebe a fila e o robô prontos, para ser testada sem
navegador nem rede. Aqui eles são montados com a configuração. A linha de comando,
a API e o agendador rodam o robô por aqui.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.banco import Execucao
from app.config import Configuracao
from app.execucao import rodar_execucao
from app.fila import ClienteFila
from app.robo import abrir_robo


@contextmanager
def abrir_fila(config: Configuracao) -> Iterator[ClienteFila]:
    """O cliente da API da fila, com a conexão aberta enquanto durar o `with`."""
    with httpx.Client(base_url=config.url_plataforma, timeout=config.espera_segundos) as http:
        yield ClienteFila(http, config.protocolo)


def rodar_na_plataforma(
    config: Configuracao, sessoes: sessionmaker[Session], id_execucao: int
) -> Execucao:
    """Roda uma execução já iniciada contra a plataforma de verdade."""
    with abrir_fila(config) as fila:
        return rodar_execucao(
            sessoes,
            id_execucao,
            fila,
            lambda: abrir_robo(config),
            config.tentativas,
            config.pasta_logs,
        )
