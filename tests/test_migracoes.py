"""As migrations do Alembic: criam o que o modelo descreve, nos dois bancos."""

import io
import logging

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from app.banco import Base, configuracao_das_migracoes, migrar


def test_as_migrations_criam_o_que_o_modelo_descreve():
    # É o que o --autogenerate faria: compara o banco migrado com o modelo. Uma
    # mudança no modelo sem a migration dela aparece aqui.
    motor = create_engine("sqlite://")
    migrar(motor)

    with motor.connect() as conexao:
        assert compare_metadata(MigrationContext.configure(conexao), Base.metadata) == []


def test_migrar_de_novo_nao_muda_nada():
    motor = create_engine("sqlite://")
    migrar(motor)
    migrar(motor)

    with motor.connect() as conexao:
        assert MigrationContext.configure(conexao).get_current_revision() is not None
    assert set(inspect(motor).get_table_names()) == {"alembic_version", "Execucao", "ExecucaoItem"}


def test_so_registra_no_log_quando_migra(caplog):
    caplog.set_level(logging.INFO)
    motor = create_engine("sqlite://")

    migrar(motor)
    migrar(motor)

    ultima = ScriptDirectory.from_config(configuracao_das_migracoes()).get_current_head()
    [registro] = [r for r in caplog.records if getattr(r, "Evento", None) == "BancoMigrado"]
    assert registro.Dados == {"De": None, "Para": ultima}


def test_as_migrations_se_desfazem():
    motor = create_engine("sqlite://")
    migrar(motor)
    config = configuracao_das_migracoes()

    with motor.begin() as conexao:
        config.attributes["connection"] = conexao
        command.downgrade(config, "base")

    assert inspect(motor).get_table_names() == ["alembic_version"]


def test_no_postgresql_o_indice_so_vale_para_as_execucoes_em_andamento():
    # Os testes rodam no SQLite. Aqui, o Alembic escreve o SQL das migrations para o
    # PostgreSQL, sem conectar. Sem o WHERE, o índice valeria para todos os status,
    # e a segunda execução com SUCESSO seria recusada.
    config = configuracao_das_migracoes()
    config.attributes["url"] = "postgresql+psycopg://"
    config.output_buffer = io.StringIO()

    command.upgrade(config, "head", sql=True)

    sql = config.output_buffer.getvalue()
    assert (
        'CREATE UNIQUE INDEX "UmaExecucaoEmAndamento" ON "Execucao" ("Status") '
        "WHERE \"Status\" = 'EM_ANDAMENTO';"
    ) in sql
