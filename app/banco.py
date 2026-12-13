"""O modelo de dados das execuções, como no enunciado, e a conexão com o banco.

Entidades, atributos e enumerações em PascalCase, com as chaves no formato ID +
Entidade. O banco é o PostgreSQL da DATABASE_URL.
"""

import logging
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import (
    DateTime,
    Engine,
    Enum,
    ForeignKey,
    Index,
    MetaData,
    Text,
    TypeDecorator,
    create_engine,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

from app.logs import evento

log = logging.getLogger(__name__)


class OrigemExecucao(StrEnum):
    MANUAL = "MANUAL"  # pedida por alguém: a API ou a linha de comando
    AGENDADA = "AGENDADA"  # o job de 30 minutos


class StatusExecucao(StrEnum):
    EM_ANDAMENTO = "EM_ANDAMENTO"
    SUCESSO = "SUCESSO"
    SUCESSO_PARCIAL = "SUCESSO_PARCIAL"
    FALHA = "FALHA"


class StatusItem(StrEnum):
    SUCESSO = "SUCESSO"
    FALHA = "FALHA"
    IGNORADO = "IGNORADO"  # a consulta já estava agendada; o item só saiu da fila


class DataHoraUTC(TypeDecorator):
    """Data e hora guardadas em UTC, e lidas de volta já com o fuso UTC.

    A coluna é um timestamp sem fuso (timestamp without time zone): sem isto, a
    hora voltaria sem ele. É a receita da documentação do SQLAlchemy, e recusa a
    data sem fuso em vez de adivinhá-lo.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, valor: datetime | None, dialect) -> datetime | None:
        if valor is None:
            return None
        if valor.utcoffset() is None:
            raise TypeError("data e hora sem fuso horário")
        return valor.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, valor: datetime | None, dialect) -> datetime | None:
        return None if valor is None else valor.replace(tzinfo=UTC)


def _enum(classe: type[StrEnum]) -> Enum:
    # Texto, e não um tipo ENUM do PostgreSQL: mudar um ENUM pede um ALTER TYPE nas
    # migrations, e o texto basta, porque só o programa grava nessas colunas.
    return Enum(classe, native_enum=False)


class Base(DeclarativeBase):
    # Um nome previsível para cada constraint: uma migration precisa do nome para
    # apagar ou trocar uma delas. É a convenção sugerida pela documentação do
    # SQLAlchemy e do Alembic.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Execucao(Base):
    """Uma RUN do robô, manual ou agendada, com a duração e os totais."""

    __tablename__ = "Execucao"

    IDExecucao: Mapped[int] = mapped_column(primary_key=True)
    Origem: Mapped[OrigemExecucao] = mapped_column(_enum(OrigemExecucao))
    Status: Mapped[StatusExecucao] = mapped_column(_enum(StatusExecucao))
    IniciadoEm: Mapped[datetime] = mapped_column(DataHoraUTC)
    FinalizadoEm: Mapped[datetime | None] = mapped_column(DataHoraUTC)
    DuracaoSegundos: Mapped[float | None]
    TotalItens: Mapped[int] = mapped_column(default=0)
    TotalSucesso: Mapped[int] = mapped_column(default=0)
    TotalFalha: Mapped[int] = mapped_column(default=0)
    MensagemErro: Mapped[str | None] = mapped_column(Text)

    # Composição: os itens pertencem à execução e somem com ela.
    Itens: Mapped[list[ExecucaoItem]] = relationship(
        cascade="all, delete-orphan", order_by="ExecucaoItem.Ordem"
    )


# Uma execução por vez: um índice único que só vale para as linhas EM_ANDAMENTO.
# O banco recusa a segunda execução em andamento, mesmo que as duas cheguem no
# mesmo instante; as que já terminaram ficam fora do índice e não se repetem nele.
_em_andamento = Execucao.Status == StatusExecucao.EM_ANDAMENTO
Index(
    "UmaExecucaoEmAndamento",
    Execucao.Status,
    unique=True,
    postgresql_where=_em_andamento,
)


class ExecucaoItem(Base):
    """O resultado de um paciente da fila dentro de uma execução."""

    __tablename__ = "ExecucaoItem"

    IDExecucaoItem: Mapped[int] = mapped_column(primary_key=True)
    IDExecucao: Mapped[int] = mapped_column(ForeignKey("Execucao.IDExecucao"), index=True)
    Ordem: Mapped[int]
    Paciente: Mapped[str]
    Status: Mapped[StatusItem] = mapped_column(_enum(StatusItem))
    Tentativas: Mapped[int]
    MensagemErro: Mapped[str | None] = mapped_column(Text)
    EvidenciaCaminho: Mapped[str | None]
    ProcessadoEm: Mapped[datetime] = mapped_column(DataHoraUTC)


# As migrations: o env.py, que conecta o Alembic ao banco, e as versões, uma por
# mudança na estrutura.
PASTA_MIGRACOES = Path(__file__).parent / "migracoes"


def configuracao_das_migracoes() -> Config:
    """A configuração do Alembic, sem arquivo: só a pasta das migrations."""
    config = Config()
    config.set_main_option("script_location", str(PASTA_MIGRACOES))
    return config


def migrar(motor: Engine) -> None:
    """Aplica as migrations que o banco ainda não tem, até a última (upgrade head).

    Num banco vazio, cria toda a estrutura; num banco em dia, não muda nada. O
    Alembic anota a versão do banco na tabela alembic_version.
    """
    config = configuracao_das_migracoes()
    with motor.begin() as conexao:
        # O env.py usa esta conexão, em vez de abrir outra.
        config.attributes["connection"] = conexao
        antes = MigrationContext.configure(conexao).get_current_revision()
        command.upgrade(config, "head")
        depois = MigrationContext.configure(conexao).get_current_revision()
    if depois != antes:
        log.info(
            "banco migrado da versão %s para a %s",
            antes or "vazia",
            depois,
            extra=evento("BancoMigrado", De=antes, Para=depois),
        )


def abrir_banco(url: str) -> sessionmaker[Session]:
    """Conecta ao banco, aplica as migrations que faltam e devolve a fábrica de sessões.

    Roda toda vez que o programa sobe: num banco novo, cria a estrutura; num banco
    de uma versão anterior, o atualiza sem perder as execuções.
    """
    # pool_pre_ping: antes de entregar uma conexão parada no pool, confere que ela
    # ainda responde e, se o banco a derrubou (reiniciou, cortou a ociosa), abre
    # outra. Sem isso, a gravação de um paciente falharia e pararia a execução.
    motor = create_engine(url, pool_pre_ping=True)
    migrar(motor)
    # Sem expirar no commit: os objetos continuam legíveis depois que a sessão fecha.
    return sessionmaker(motor, expire_on_commit=False)
