"""O PostgreSQL dos testes: o mesmo banco da aplicação, num container descartável.

O container sobe uma vez, quando o primeiro teste pede o banco, e serve a todos.
Cada teste encontra as tabelas vazias. No fim, o testcontainers apaga o
container, mesmo que o pytest seja interrompido. Os testes precisam do Docker.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from testcontainers.community.postgres import PostgresContainer

from app.banco import abrir_banco, migrar

# A mesma imagem do compose.yaml.
IMAGEM_POSTGRES = "postgres:19-alpine"


@pytest.fixture(scope="session")
def postgres() -> Iterator[Engine]:
    """Sobe o PostgreSQL, cria a estrutura com as migrations e devolve o motor dele."""
    with PostgresContainer(IMAGEM_POSTGRES, driver="psycopg") as container:
        motor = create_engine(container.get_connection_url())
        migrar(motor)
        yield motor
        motor.dispose()


@pytest.fixture
def url_banco(postgres: Engine) -> str:
    """A URL do banco dos testes, já sem nenhuma execução.

    Esvaziar as tabelas é bem mais rápido que criar outro banco. O RESTART IDENTITY
    faz o IDExecucao recomeçar do 1. Se um teste deixou uma transação aberta, o
    TRUNCATE esperaria por ela sem fim: o lock_timeout o faz falhar com o motivo.
    """
    with postgres.begin() as conexao:
        conexao.execute(text("SET LOCAL lock_timeout = '5s'"))
        conexao.execute(text('TRUNCATE "ExecucaoItem", "Execucao" RESTART IDENTITY'))
    return postgres.url.render_as_string(hide_password=False)


@pytest.fixture
def sessoes(url_banco: str) -> Iterator[sessionmaker[Session]]:
    """As sessões do banco dos testes, abertas como a aplicação as abre."""
    sessoes = abrir_banco(url_banco)
    yield sessoes
    # Devolve as conexões: o PostgreSQL aceita um número limitado delas.
    sessoes.kw["bind"].dispose()


@pytest.fixture
def banco_vazio(postgres: Engine) -> Iterator[Engine]:
    """Um banco novo, sem nenhuma tabela, no mesmo servidor: para as migrations."""
    # O CREATE DATABASE e o DROP DATABASE não rodam dentro de uma transação.
    administrador = postgres.execution_options(isolation_level="AUTOCOMMIT")
    with administrador.connect() as conexao:
        conexao.execute(text("CREATE DATABASE vazio"))
    motor = create_engine(postgres.url.set(database="vazio"))
    yield motor
    motor.dispose()
    with administrador.connect() as conexao:
        conexao.execute(text("DROP DATABASE vazio WITH (FORCE)"))
