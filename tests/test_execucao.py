import pytest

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
    """A tela em memória: as consultas já agendadas e os pacientes que falham ao agendar."""

    def __init__(self, eventos, ja_agendados=(), falham=()):
        self.eventos = eventos
        self.agendados = set(ja_agendados)
        self.falham = set(falham)

    def abrir_tela_de_agendamento(self):
        pass

    def ja_agendado(self, item):
        return item.ordem in self.agendados

    def agendar(self, item):
        if item.ordem in self.falham:
            raise RuntimeError("o popup não abriu")
        self.agendados.add(item.ordem)
        self.eventos.append(f"agendou {item.ordem}")


def test_agenda_cada_paciente_e_so_depois_tira_da_fila():
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)

    resultados = executar(fila, RoboFalso(eventos))

    assert eventos == ["agendou 1", "removeu 1", "agendou 2", "removeu 2"]
    assert [r.status for r in resultados] == [StatusItem.SUCESSO, StatusItem.SUCESSO]


def test_consulta_ja_agendada_nao_e_agendada_de_novo_e_sai_da_fila():
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)

    [resultado] = executar(fila, RoboFalso(eventos, ja_agendados={1}))

    assert eventos == ["removeu 1"]
    assert resultado.status == StatusItem.IGNORADO


def test_falha_num_paciente_nao_interrompe_os_outros_nem_o_tira_da_fila():
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)

    resultados = executar(fila, RoboFalso(eventos, falham={1}))

    assert eventos == ["agendou 2", "removeu 2"]
    assert resultados[0] == ResultadoItem(1, "Paciente 1", StatusItem.FALHA, "o popup não abriu")
    assert resultados[1].status == StatusItem.SUCESSO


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
    resultados = [ResultadoItem(i, f"Paciente {i}", s) for i, s in enumerate(status_dos_itens)]

    assert status_da_execucao(resultados) == esperado
