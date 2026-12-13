from contextlib import nullcontext

import pytest

from app.banco import Execucao, OrigemExecucao, StatusExecucao, abrir_banco
from app.comandos import (
    destravar,
    detalhar_execucao,
    executar,
    listar_execucoes,
    main,
    mostrar_fila,
    resetar,
)
from app.config import Configuracao
from app.execucao import (
    ExecucaoEmAndamento,
    execucao_em_andamento,
    iniciar_execucao,
    rodar_execucao,
)
from app.servidor import criar_app
from tests.exemplos import FilaFalsa, RoboFalso, item_exemplo


def responder(monkeypatch, resposta: str) -> None:
    """Responde à pergunta de confirmação, como alguém no terminal."""
    monkeypatch.setattr("builtins.input", lambda pergunta: resposta)


def execucao_terminada(sessoes, itens=(), recusar=()) -> int:
    id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
    robo = RoboFalso(recusar)
    rodar_execucao(sessoes, id_execucao, FilaFalsa(itens), lambda: nullcontext(robo))
    return id_execucao


# ---------- executar ----------


@pytest.fixture
def config(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # longe de um .env de verdade
    return Configuracao(
        url_plataforma="https://plataforma.teste",
        protocolo="00000000-0000-0000-0000-000000000000",
        database_url=f"sqlite:///{tmp_path / 'teste.db'}",
    )


def test_executar_recusado_diz_qual_execucao_esta_em_andamento(capsys, config):
    em_andamento = iniciar_execucao(abrir_banco(config.database_url), OrigemExecucao.AGENDADA)

    assert executar(config) == 1

    saida = capsys.readouterr().out
    assert f"já há uma execução em andamento (IDExecucao {em_andamento})." in saida


def test_executar_recusado_sem_o_id_da_que_terminou_nesse_meio_tempo(monkeypatch, capsys, config):
    def recusar(sessoes, origem):
        raise ExecucaoEmAndamento(None)

    monkeypatch.setattr("app.comandos.iniciar_execucao", recusar)

    assert executar(config) == 1
    assert "já há uma execução em andamento. Tente de novo" in capsys.readouterr().out


# ---------- fila ----------


def test_fila_mostra_os_pendentes(capsys):
    fila = FilaFalsa([item_exemplo(1)], removidos=[item_exemplo(2)])

    assert mostrar_fila(fila) == 0

    saida = capsys.readouterr().out
    assert "1 paciente(s) pendente(s)" in saida
    assert " 1  22/02/2027 09:00  Paciente 1 · Retorno · Dra. Helena Martins" in saida
    assert "Paciente 2" not in saida


def test_fila_com_todos_mostra_tambem_os_que_sairam(capsys):
    fila = FilaFalsa([item_exemplo(1)], removidos=[item_exemplo(2)])

    mostrar_fila(fila, todos=True)

    saida = capsys.readouterr().out
    assert "1 paciente(s) já fora da fila" in saida
    assert " 2  22/02/2027 09:00  Paciente 2" in saida


# ---------- resetar ----------


@pytest.mark.parametrize("resposta", ["", "n", "não"])
def test_resetar_sem_confirmacao_nao_mexe_na_fila(monkeypatch, resposta):
    responder(monkeypatch, resposta)
    fila = FilaFalsa()

    assert resetar(fila) == 1
    assert fila.resets == []


@pytest.mark.parametrize("resposta", ["s", "S", "sim"])
def test_resetar_confirmado_apaga_os_agendamentos(monkeypatch, capsys, resposta):
    responder(monkeypatch, resposta)
    fila = FilaFalsa(removidos=[item_exemplo(1), item_exemplo(2)])

    assert resetar(fila) == 0

    assert fila.resets == [False]
    saida = capsys.readouterr().out
    assert "APAGADAS" in saida
    assert "Fila resetada: 2 paciente(s) pendente(s)." in saida


def test_resetar_com_sim_nao_pergunta_e_pode_manter_os_agendamentos(monkeypatch):
    def nao_pergunte(pergunta):
        raise AssertionError("não devia perguntar")

    monkeypatch.setattr("builtins.input", nao_pergunte)
    fila = FilaFalsa()

    assert resetar(fila, manter_agendamentos=True, sim=True) == 0
    assert fila.resets == [True]


def test_resetar_sem_ninguem_para_responder_nao_mexe_na_fila(monkeypatch):
    def sem_terminal(pergunta):
        raise EOFError

    monkeypatch.setattr("builtins.input", sem_terminal)
    fila = FilaFalsa()

    assert resetar(fila) == 1
    assert fila.resets == []


# ---------- execucoes ----------


def test_lista_as_execucoes_da_mais_nova_para_a_mais_antiga(capsys):
    sessoes = abrir_banco("sqlite://")
    terminada = execucao_terminada(sessoes)
    em_andamento = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)

    assert listar_execucoes(sessoes) == 0

    _, primeira, segunda = capsys.readouterr().out.splitlines()
    assert primeira.split()[0] == str(em_andamento)
    assert "AGENDADA" in primeira and "EM_ANDAMENTO" in primeira and "—" in primeira
    assert segunda.split()[0] == str(terminada)
    assert "MANUAL" in segunda and "SUCESSO" in segunda


def test_lista_vazia(capsys):
    assert listar_execucoes(abrir_banco("sqlite://")) == 0
    assert capsys.readouterr().out == "Nenhuma execução registrada.\n"


def test_detalha_a_execucao_com_os_pacientes(capsys, tmp_path):
    sessoes = abrir_banco("sqlite://")
    id_execucao = execucao_terminada(sessoes, [item_exemplo(1), item_exemplo(2)], recusar={2})

    assert detalhar_execucao(sessoes, id_execucao, tmp_path) == 0

    saida = capsys.readouterr().out
    assert " 1  SUCESSO   1x  Paciente 1\n" in saida
    assert " 2  FALHA     1x  Paciente 2  (a plataforma recusou)" in saida
    assert "    print: evidencias/ordem-2.png" in saida
    assert f"Execução {id_execucao}: SUCESSO_PARCIAL (MANUAL)" in saida
    assert "2 paciente(s): 1 sucesso(s), 1 falha(s)" in saida
    assert f"Log: {tmp_path / f'execucao-{id_execucao}.jsonl'}" in saida


def test_execucao_inexistente(capsys, tmp_path):
    assert detalhar_execucao(abrir_banco("sqlite://"), 99, tmp_path) == 1
    assert "Execução 99 não encontrada." in capsys.readouterr().out


# ---------- destravar ----------


def test_destravar_sem_execucao_em_andamento_nao_faz_nada(capsys, tmp_path):
    sessoes = abrir_banco("sqlite://")
    execucao_terminada(sessoes)

    assert destravar(sessoes, tmp_path) == 0
    assert "nada a destravar" in capsys.readouterr().out


def test_destravar_confirmado_encerra_a_execucao_presa(monkeypatch, capsys, tmp_path):
    responder(monkeypatch, "s")
    sessoes = abrir_banco("sqlite://")
    presa = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)

    assert destravar(sessoes, tmp_path) == 0

    assert execucao_em_andamento(sessoes) is None
    saida = capsys.readouterr().out
    assert f"A execução {presa} está EM_ANDAMENTO" in saida
    assert f"Execução {presa}: FALHA (AGENDADA)" in saida


def test_destravar_nao_mexe_na_execucao_que_terminou_durante_a_pergunta(
    monkeypatch, capsys, tmp_path
):
    sessoes = abrir_banco("sqlite://")
    id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)

    def robo_termina_e_responde_sim(pergunta):
        rodar_execucao(sessoes, id_execucao, FilaFalsa(), lambda: nullcontext(RoboFalso()))
        return "s"

    monkeypatch.setattr("builtins.input", robo_termina_e_responde_sim)

    assert destravar(sessoes, tmp_path) == 1

    assert "terminou sozinha nesse meio-tempo" in capsys.readouterr().out
    with sessoes() as sessao:
        assert sessao.get(Execucao, id_execucao).Status == StatusExecucao.SUCESSO


def test_destravar_sem_confirmacao_mantem_a_execucao(monkeypatch, tmp_path):
    responder(monkeypatch, "n")
    sessoes = abrir_banco("sqlite://")
    presa = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)

    assert destravar(sessoes, tmp_path) == 1

    execucao = execucao_em_andamento(sessoes)
    assert (execucao.IDExecucao, execucao.Status) == (presa, StatusExecucao.EM_ANDAMENTO)


# ---------- main ----------


def test_sem_comando_mostra_a_ajuda(capsys):
    assert main([]) == 2
    saida = capsys.readouterr().out
    for comando in ("api", "executar", "fila", "resetar", "execucoes", "destravar"):
        assert comando in saida


def test_api_sobe_o_servidor_como_o_uvicorn(monkeypatch):
    chamadas = []
    monkeypatch.setattr(
        "app.comandos.uvicorn.run", lambda app, **opcoes: chamadas.append((app, opcoes))
    )

    assert main(["api", "--porta", "9000"]) == 0

    assert chamadas == [(criar_app, {"factory": True, "host": "127.0.0.1", "port": 9000})]


def test_main_le_a_configuracao_e_abre_o_banco_dela(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)  # longe de um .env de verdade
    monkeypatch.setenv("URL_PLATAFORMA", "https://plataforma.teste")
    monkeypatch.setenv("PROTOCOLO", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'teste.db'}")

    assert main(["execucoes"]) == 0
    assert "Nenhuma execução registrada." in capsys.readouterr().out
    assert (tmp_path / "teste.db").exists()
