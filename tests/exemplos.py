"""Dados de exemplo e uma fila e um robô falsos, para os testes. Nada vem da fila real."""

from dataclasses import replace
from datetime import date, time

from app.erros import FalhaDefinitiva
from app.fila import ItemFila


def item_exemplo(ordem: int = 1, **mudancas) -> ItemFila:
    item = ItemFila(
        ordem=ordem,
        paciente=f"Paciente {ordem}",
        data=date(2027, 2, 22),
        hora=time(9, 0),
        crm_medico="123456-SP",
        medico="Dra. Helena Martins",
        tipo_consulta="Retorno",
    )
    return replace(item, **mudancas)


class FilaFalsa:
    """A fila em memória. Anota em `resets` cada resetar, com o manter_agendamentos."""

    def __init__(self, pendentes=(), removidos=()):
        self._pendentes = list(pendentes)
        self._removidos = list(removidos)
        self.resets = []

    def pendentes(self):
        return self._pendentes

    def removidos(self):
        return self._removidos

    def remover(self, ordem):
        pass

    def resetar(self, manter_agendamentos=False):
        self.resets.append(manter_agendamentos)
        return self._removidos + self._pendentes


class RoboFalso:
    """Agenda todos, menos os de `recusar`, que a plataforma recusa. Os de
    `ja_agendados` já estão na tabela da tela."""

    def __init__(self, recusar=(), ja_agendados=()):
        self.recusar = set(recusar)
        self.ja_agendados = set(ja_agendados)

    def abrir_tela_de_agendamento(self):
        pass

    def ja_agendado(self, item):
        return item.ordem in self.ja_agendados

    def agendar(self, item):
        if item.ordem in self.recusar:
            raise FalhaDefinitiva("a plataforma recusou")

    def capturar_tela(self, nome):
        return f"evidencias/{nome}.png"
