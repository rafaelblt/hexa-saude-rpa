"""As migrations do Alembic: criam o que o modelo descreve, num banco que nasce vazio."""

import logging

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect

from app.banco import Base, configuracao_das_migracoes, migrar


def test_as_migrations_criam_o_que_o_modelo_descreve(banco_vazio):
    # É o que o --autogenerate faria: compara o banco migrado com o modelo. Uma
    # mudança no modelo sem a migration dela aparece aqui.
    migrar(banco_vazio)

    with banco_vazio.connect() as conexao:
        assert compare_metadata(MigrationContext.configure(conexao), Base.metadata) == []


def test_migrar_de_novo_nao_muda_nada(banco_vazio):
    migrar(banco_vazio)
    migrar(banco_vazio)

    with banco_vazio.connect() as conexao:
        assert MigrationContext.configure(conexao).get_current_revision() is not None
    assert set(inspect(banco_vazio).get_table_names()) == {
        "alembic_version",
        "Execucao",
        "ExecucaoItem",
    }


def test_so_registra_no_log_quando_migra(banco_vazio, caplog):
    caplog.set_level(logging.INFO)

    migrar(banco_vazio)
    migrar(banco_vazio)

    ultima = ScriptDirectory.from_config(configuracao_das_migracoes()).get_current_head()
    [registro] = [r for r in caplog.records if getattr(r, "Evento", None) == "BancoMigrado"]
    assert registro.Dados == {"De": None, "Para": ultima}


def test_as_migrations_se_desfazem(banco_vazio):
    migrar(banco_vazio)
    config = configuracao_das_migracoes()

    with banco_vazio.begin() as conexao:
        config.attributes["connection"] = conexao
        command.downgrade(config, "base")

    assert inspect(banco_vazio).get_table_names() == ["alembic_version"]
