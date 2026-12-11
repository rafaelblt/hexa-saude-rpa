import pytest

from app.erros import FalhaDefinitiva, FalhaPassageira
from app.execucao import (
    ResultadoItem,
    StatusExecucao,
    StatusItem,
    executar,
    status_da_execucao,
)
from app.fila import ItemJaRemovido
from tests.exemplos import item_exemplo


class FilaFalsa:
    """A fila em memória. Anota em `eventos` cada remoção."""

    def __init__(self, itens, eventos, ja_removidos=()):
        self.itens = itens
        self.eventos = eventos
        self.ja_removidos = set(ja_removidos)

    def pendentes(self):
        return list(self.itens)

    def remover(self, ordem):
        if ordem in self.ja_removidos:
            raise ItemJaRemovido(f"Item {ordem} já foi removido")
        self.eventos.append(f"removeu {ordem}")


class RoboFalso:
    """A tela em memória: as consultas já agendadas e os erros ao agendar.

    `erros[ordem]` são os erros das chamadas de agendar daquele paciente, um por
    chamada; quando acabam, agendar funciona.
    """

    def __init__(self, eventos, ja_agendados=(), erros=None):
        self.eventos = eventos
        self.agendados = set(ja_agendados)
        self.erros = {ordem: list(lista) for ordem, lista in (erros or {}).items()}

    def abrir_tela_de_agendamento(self):
        pass

    def ja_agendado(self, item):
        return item.ordem in self.agendados

    def agendar(self, item):
        if self.erros.get(item.ordem):
            raise self.erros[item.ordem].pop(0)
        self.agendados.add(item.ordem)
        self.eventos.append(f"agendou {item.ordem}")

    def capturar_tela(self, nome):
        self.eventos.append(f"print {nome}")
        return f"evidencias/{nome}.png"


class RoboQueConfirmaEDemora(RoboFalso):
    """Confirma e a plataforma grava, mas a página nova não carrega a tempo."""

    def agendar(self, item):
        super().agendar(item)
        raise FalhaPassageira("a página não recarregou depois de confirmar")


def test_agenda_cada_paciente_e_so_depois_tira_da_fila():
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)

    resultados = executar(fila, RoboFalso(eventos))

    assert eventos == ["agendou 1", "removeu 1", "agendou 2", "removeu 2"]
    assert resultados == [
        ResultadoItem(1, "Paciente 1", StatusItem.SUCESSO, tentativas=1),
        ResultadoItem(2, "Paciente 2", StatusItem.SUCESSO, tentativas=1),
    ]


def test_consulta_ja_agendada_nao_e_agendada_de_novo_e_sai_da_fila():
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)

    [resultado] = executar(fila, RoboFalso(eventos, ja_agendados={1}))

    assert eventos == ["removeu 1"]
    assert resultado.status == StatusItem.IGNORADO


def test_falha_definitiva_nao_tenta_de_novo_e_salva_o_print():
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)
    robo = RoboFalso(eventos, erros={1: [FalhaDefinitiva("o médico já tem consulta")]})

    resultados = executar(fila, robo, tentativas=3)

    assert eventos == ["print ordem-1", "agendou 2", "removeu 2"]
    assert resultados[0] == ResultadoItem(
        1,
        "Paciente 1",
        StatusItem.FALHA,
        tentativas=1,
        mensagem="o médico já tem consulta",
        evidencia="evidencias/ordem-1.png",
    )
    assert resultados[1].status == StatusItem.SUCESSO


def test_falha_passageira_ganha_nova_tentativa():
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)
    robo = RoboFalso(eventos, erros={1: [FalhaPassageira("a página demorou")]})

    [resultado] = executar(fila, robo, tentativas=3)

    assert eventos == ["agendou 1", "removeu 1"]
    assert resultado == ResultadoItem(1, "Paciente 1", StatusItem.SUCESSO, tentativas=2)


def test_falha_passageira_em_todas_as_tentativas_vira_falha():
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)
    robo = RoboFalso(eventos, erros={1: [FalhaPassageira("a página demorou")] * 3})

    [resultado] = executar(fila, robo, tentativas=3)

    assert eventos == ["print ordem-1"]
    assert resultado.status == StatusItem.FALHA
    assert resultado.tentativas == 3
    assert resultado.mensagem == "a página demorou"


def test_erro_inesperado_nao_tenta_de_novo_nem_interrompe_os_outros():
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)
    robo = RoboFalso(eventos, erros={1: [KeyError("defeito")]})

    resultados = executar(fila, robo, tentativas=3)

    assert eventos == ["print ordem-1", "agendou 2", "removeu 2"]
    assert (resultados[0].status, resultados[0].tentativas) == (StatusItem.FALHA, 1)
    assert resultados[1].status == StatusItem.SUCESSO


def test_confirmacao_que_gravou_e_demorou_nao_agenda_de_novo_e_conta_como_sucesso():
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)

    [resultado] = executar(fila, RoboQueConfirmaEDemora(eventos), tentativas=3)

    # A segunda tentativa acha a consulta na tabela e só tira o paciente da fila.
    assert eventos == ["agendou 1", "removeu 1"]
    assert resultado == ResultadoItem(1, "Paciente 1", StatusItem.SUCESSO, tentativas=2)


def test_so_a_falha_inesperada_vai_para_o_log_com_traceback(caplog):
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)
    robo = RoboFalso(eventos, erros={1: [FalhaDefinitiva("recusou")], 2: [KeyError("defeito")]})

    executar(fila, robo)

    falhas = [registro for registro in caplog.records if registro.levelname == "ERROR"]
    assert [bool(registro.exc_info) for registro in falhas] == [False, True]


def test_item_que_ja_tinha_saido_da_fila_nao_vira_falha():
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos, ja_removidos={1})

    [resultado] = executar(fila, RoboFalso(eventos))

    assert eventos == ["agendou 1"]
    assert resultado.status == StatusItem.SUCESSO


def test_fila_vazia_nao_faz_nada():
    eventos = []

    assert executar(FilaFalsa([], eventos), RoboFalso(eventos)) == []
    assert eventos == []


def test_tentativas_precisa_ser_pelo_menos_1():
    with pytest.raises(ValueError):
        executar(FilaFalsa([], []), RoboFalso([]), tentativas=0)


@pytest.mark.parametrize(
    ("status_dos_itens", "esperado"),
    [
        ([], StatusExecucao.SUCESSO),
        ([StatusItem.SUCESSO, StatusItem.IGNORADO], StatusExecucao.SUCESSO),
        ([StatusItem.SUCESSO, StatusItem.FALHA], StatusExecucao.SUCESSO_PARCIAL),
        ([StatusItem.IGNORADO, StatusItem.FALHA], StatusExecucao.SUCESSO_PARCIAL),
        ([StatusItem.FALHA, StatusItem.FALHA], StatusExecucao.FALHA),
    ],
)
def test_status_da_execucao(status_dos_itens, esperado):
    resultados = [
        ResultadoItem(i, f"Paciente {i}", s, tentativas=1) for i, s in enumerate(status_dos_itens)
    ]

    assert status_da_execucao(resultados) == esperado
