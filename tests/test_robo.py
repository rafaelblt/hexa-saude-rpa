"""O que a tela deve mostrar para cada item. Sem navegador: só as regras de conferência."""

from datetime import date, time

from app.robo import LinhaTabela, divergencias, linha_esperada, resumo_esperado
from tests.exemplos import item_exemplo


def test_linha_esperada_na_tabela():
    item = item_exemplo(paciente="Úrsula Exemplo", data=date(2027, 3, 8), hora=time(16, 0))

    assert linha_esperada(item) == LinhaTabela(
        paciente="Úrsula Exemplo",
        tipo_consulta="Retorno",
        quando="08/03/2027 16:00",
        medico="Dra. Helena Martins",
    )


def test_resumo_esperado_no_popup():
    item = item_exemplo(paciente="Úrsula Exemplo", data=date(2027, 3, 8), hora=time(16, 0))

    assert resumo_esperado(item) == {
        "paciente": "Úrsula Exemplo",
        "data": "08/03/2027",
        "hora": "16:00",
        "medico": "Dra. Helena Martins\nCRM 123456-SP",
        "tipo": "Retorno",
    }


def test_sem_divergencias_quando_a_tela_bate():
    esperado = resumo_esperado(item_exemplo())

    assert divergencias(esperado, dict(esperado)) == []


def test_divergencias_apontam_o_campo_diferente():
    esperado = resumo_esperado(item_exemplo())
    na_tela = esperado | {"data": "02/22/2027"}

    assert divergencias(esperado, na_tela) == ["data: esperado '22/02/2027', na tela '02/22/2027'"]
