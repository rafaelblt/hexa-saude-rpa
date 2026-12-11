"""O modelo de dados das execuções, como no enunciado, e a conexão com o banco.

Entidades, atributos e enumerações em PascalCase, com as chaves no formato ID +
Entidade. O mesmo código serve ao SQLite e ao PostgreSQL: só muda a DATABASE_URL.
"""

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Text, TypeDecorator, create_engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)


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

    O SQLite não guarda o fuso: sem isto, a hora voltaria sem ele. É a receita da
    documentação do SQLAlchemy, e recusa a data sem fuso em vez de adivinhá-lo.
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
    # Texto comum, e não um tipo ENUM do PostgreSQL: igual nos dois bancos.
    return Enum(classe, native_enum=False)


class Base(DeclarativeBase):
    pass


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
    sqlite_where=_em_andamento,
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


def abrir_banco(url: str) -> sessionmaker[Session]:
    """Conecta ao banco, cria as tabelas que faltam e devolve a fábrica de sessões.

    É o script de inicialização: o create_all só cria o que ainda não existe, então
    roda toda vez que o programa sobe. Não há migrations: se o modelo mudar, o banco
    de desenvolvimento é apagado e criado de novo.
    """
    motor = create_engine(url)
    Base.metadata.create_all(motor)
    # Sem expirar no commit: os objetos continuam legíveis depois que a sessão fecha.
    return sessionmaker(motor, expire_on_commit=False)
