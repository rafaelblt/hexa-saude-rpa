"""Dados de exemplo para os testes. Nenhum vem da fila real."""

from dataclasses import replace
from datetime import date, time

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
