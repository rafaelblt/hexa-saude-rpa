"""cria as tabelas Execucao e ExecucaoItem

Revision ID: 95cce12fdaa3
Revises:
Create Date: 2026-12-12 22:29:19.640937

A estrutura que o create_all criava até aqui: gerada pelo --autogenerate e revisada
à mão.
"""

import sqlalchemy as sa
from alembic import op

revision: str = "95cce12fdaa3"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "Execucao",
        sa.Column("IDExecucao", sa.Integer(), nullable=False),
        sa.Column(
            "Origem",
            sa.Enum("MANUAL", "AGENDADA", name="origemexecucao", native_enum=False),
            nullable=False,
        ),
        sa.Column(
            "Status",
            sa.Enum(
                "EM_ANDAMENTO",
                "SUCESSO",
                "SUCESSO_PARCIAL",
                "FALHA",
                name="statusexecucao",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("IniciadoEm", sa.DateTime(), nullable=False),
        sa.Column("FinalizadoEm", sa.DateTime(), nullable=True),
        sa.Column("DuracaoSegundos", sa.Double(), nullable=True),
        sa.Column("TotalItens", sa.Integer(), nullable=False),
        sa.Column("TotalSucesso", sa.Integer(), nullable=False),
        sa.Column("TotalFalha", sa.Integer(), nullable=False),
        sa.Column("MensagemErro", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("IDExecucao", name=op.f("pk_Execucao")),
    )
    # Uma execução por vez: o índice único só vale para as linhas EM_ANDAMENTO.
    em_andamento = sa.text("\"Status\" = 'EM_ANDAMENTO'")
    op.create_index(
        "UmaExecucaoEmAndamento",
        "Execucao",
        ["Status"],
        unique=True,
        sqlite_where=em_andamento,
        postgresql_where=em_andamento,
    )

    op.create_table(
        "ExecucaoItem",
        sa.Column("IDExecucaoItem", sa.Integer(), nullable=False),
        sa.Column("IDExecucao", sa.Integer(), nullable=False),
        sa.Column("Ordem", sa.Integer(), nullable=False),
        sa.Column("Paciente", sa.String(), nullable=False),
        sa.Column(
            "Status",
            sa.Enum("SUCESSO", "FALHA", "IGNORADO", name="statusitem", native_enum=False),
            nullable=False,
        ),
        sa.Column("Tentativas", sa.Integer(), nullable=False),
        sa.Column("MensagemErro", sa.Text(), nullable=True),
        sa.Column("EvidenciaCaminho", sa.String(), nullable=True),
        sa.Column("ProcessadoEm", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["IDExecucao"],
            ["Execucao.IDExecucao"],
            name=op.f("fk_ExecucaoItem_IDExecucao_Execucao"),
        ),
        sa.PrimaryKeyConstraint("IDExecucaoItem", name=op.f("pk_ExecucaoItem")),
    )
    op.create_index(
        op.f("ix_ExecucaoItem_IDExecucao"), "ExecucaoItem", ["IDExecucao"], unique=False
    )


def downgrade() -> None:
    op.drop_table("ExecucaoItem")  # leva junto o índice dele
    op.drop_table("Execucao")  # e este, o UmaExecucaoEmAndamento
