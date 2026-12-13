"""O ambiente das migrations: como o Alembic chega ao banco.

Roda de três jeitos:

- Pelo abrir_banco (app/banco.py), toda vez que o programa sobe, com a conexão
  já aberta: é assim que a API, a linha de comando e os testes migram o banco.
- Pela linha de comando do Alembic, no desenvolvimento, com o banco da
  DATABASE_URL, lida como no resto do programa:
  uv run alembic revision --autogenerate -m "o que mudou"
  compara o modelo com o banco e escreve a migration nova em versions/.
- Com --sql, sem banco: uv run alembic upgrade head --sql mostra o SQL.
"""

from typing import Literal

from alembic import context
from sqlalchemy import Connection, TypeDecorator, create_engine

from app.banco import Base
from app.config import Configuracao

config = context.config


def tipo_do_banco(tipo: str, objeto, contexto) -> str | Literal[False]:
    """No --autogenerate, escreve o tipo que o banco guarda (sa.DateTime()), e não o
    do programa (app.banco.DataHoraUTC()): a migration não importa o modelo, que pode
    mudar depois dela."""
    if tipo == "type" and isinstance(objeto, TypeDecorator):
        return f"sa.{objeto.impl!r}"
    return False  # o resto, como o Alembic escreve


opcoes = dict(
    # O modelo, para o --autogenerate comparar com o banco.
    target_metadata=Base.metadata,
    render_item=tipo_do_banco,
    # O SQLite quase não altera uma tabela que existe: nas mudanças, o Alembic
    # cria a tabela nova, copia as linhas e troca as duas. No PostgreSQL, faz o
    # ALTER TABLE de sempre.
    render_as_batch=True,
)


def migrar(conexao: Connection) -> None:
    context.configure(connection=conexao, **opcoes)
    with context.begin_transaction():
        context.run_migrations()


def url_do_banco() -> str:
    # Um teste pode passar a URL; a linha de comando usa a do programa.
    return config.attributes.get("url") or Configuracao().database_url


if "connection" in config.attributes:  # pelo abrir_banco
    migrar(config.attributes["connection"])
elif context.is_offline_mode():  # com --sql: só escreve o SQL
    context.configure(url=url_do_banco(), literal_binds=True, **opcoes)
    with context.begin_transaction():
        context.run_migrations()
else:  # pela linha de comando do Alembic
    with create_engine(url_do_banco()).connect() as conexao:
        migrar(conexao)
