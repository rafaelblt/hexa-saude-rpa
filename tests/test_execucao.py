import json
import logging
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime

import pytest

from app.banco import (
    Execucao,
    ExecucaoItem,
    OrigemExecucao,
    StatusExecucao,
    StatusItem,
)
from app.erros import FalhaDefinitiva, FalhaPassageira
from app.execucao import (
    ExecucaoEmAndamento,
    ResultadoItem,
    encerrar_execucao_presa,
    execucao_em_andamento,
    iniciar_execucao,
    rodar_execucao,
    status_da_execucao,
)
from app.fila import FilaIndisponivel, ItemJaRemovido
from app.logs import caminho_do_log
from tests.exemplos import item_exemplo, pasta_que_nao_abre


class FilaFalsa:
    """A fila em memória. Anota em `eventos` cada remoção; com `erro`, não responde."""

    def __init__(self, itens, eventos, ja_removidos=(), erro=None):
        self.itens = itens
        self.eventos = eventos
        self.ja_removidos = set(ja_removidos)
        self.erro = erro

    def pendentes(self):
        if self.erro:
            raise self.erro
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


def rodar(sessoes, fila, robo, tentativas=1, abrir_robo=None) -> Execucao:
    """Uma execução completa, registrada no banco dos testes."""
    id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
    abrir_robo = abrir_robo or (lambda: nullcontext(robo))
    return rodar_execucao(sessoes, id_execucao, fila, abrir_robo, tentativas)


def executar(sessoes, fila, robo, tentativas=1) -> list[ResultadoItem]:
    """Roda a execução e devolve os pacientes como ficaram gravados no banco."""
    return [
        ResultadoItem(
            i.Ordem, i.Paciente, i.Status, i.Tentativas, i.MensagemErro, i.EvidenciaCaminho
        )
        for i in rodar(sessoes, fila, robo, tentativas).Itens
    ]


def test_agenda_cada_paciente_e_so_depois_tira_da_fila(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)

    resultados = executar(sessoes, fila, RoboFalso(eventos))

    assert eventos == ["agendou 1", "removeu 1", "agendou 2", "removeu 2"]
    assert resultados == [
        ResultadoItem(1, "Paciente 1", StatusItem.SUCESSO, tentativas=1),
        ResultadoItem(2, "Paciente 2", StatusItem.SUCESSO, tentativas=1),
    ]


def test_consulta_ja_agendada_nao_e_agendada_de_novo_e_sai_da_fila(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)

    [resultado] = executar(sessoes, fila, RoboFalso(eventos, ja_agendados={1}))

    assert eventos == ["removeu 1"]
    assert resultado.status == StatusItem.IGNORADO


def test_falha_definitiva_nao_tenta_de_novo_e_salva_o_print(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)
    robo = RoboFalso(eventos, erros={1: [FalhaDefinitiva("o médico já tem consulta")]})

    resultados = executar(sessoes, fila, robo, tentativas=3)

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


def test_falha_passageira_ganha_nova_tentativa(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)
    robo = RoboFalso(eventos, erros={1: [FalhaPassageira("a página demorou")]})

    [resultado] = executar(sessoes, fila, robo, tentativas=3)

    assert eventos == ["agendou 1", "removeu 1"]
    assert resultado == ResultadoItem(1, "Paciente 1", StatusItem.SUCESSO, tentativas=2)


def test_falha_passageira_em_todas_as_tentativas_vira_falha(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)
    robo = RoboFalso(eventos, erros={1: [FalhaPassageira("a página demorou")] * 3})

    [resultado] = executar(sessoes, fila, robo, tentativas=3)

    assert eventos == ["print ordem-1"]
    assert resultado.status == StatusItem.FALHA
    assert resultado.tentativas == 3
    assert resultado.mensagem == "a página demorou"


def test_erro_inesperado_nao_tenta_de_novo_nem_interrompe_os_outros(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)
    robo = RoboFalso(eventos, erros={1: [KeyError("defeito")]})

    resultados = executar(sessoes, fila, robo, tentativas=3)

    assert eventos == ["print ordem-1", "agendou 2", "removeu 2"]
    assert (resultados[0].status, resultados[0].tentativas) == (StatusItem.FALHA, 1)
    assert resultados[1].status == StatusItem.SUCESSO


def test_confirmacao_que_gravou_e_demorou_nao_agenda_de_novo_e_conta_como_sucesso(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)

    [resultado] = executar(sessoes, fila, RoboQueConfirmaEDemora(eventos), tentativas=3)

    # A segunda tentativa acha a consulta na tabela e só tira o paciente da fila.
    assert eventos == ["agendou 1", "removeu 1"]
    assert resultado == ResultadoItem(1, "Paciente 1", StatusItem.SUCESSO, tentativas=2)


def test_a_mensagem_de_erro_guarda_so_a_primeira_linha(sessoes):
    # Como o Selenium, que junta à mensagem o stacktrace do navegador.
    erro = RuntimeError("element click intercepted\nStacktrace:\n#0 0x5e95c6291eca <unknown>")
    eventos = []
    robo = RoboFalso(eventos, erros={1: [erro]})

    [resultado] = executar(sessoes, FilaFalsa([item_exemplo(1)], eventos), robo)

    assert resultado.mensagem == "element click intercepted"


def test_so_a_falha_inesperada_vai_para_o_log_com_traceback(sessoes, caplog):
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)
    robo = RoboFalso(eventos, erros={1: [FalhaDefinitiva("recusou")], 2: [KeyError("defeito")]})

    executar(sessoes, fila, robo)

    falhas = [registro for registro in caplog.records if registro.levelname == "ERROR"]
    assert [bool(registro.exc_info) for registro in falhas] == [False, True]


def test_item_que_ja_tinha_saido_da_fila_nao_vira_falha(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos, ja_removidos={1})

    [resultado] = executar(sessoes, fila, RoboFalso(eventos))

    assert eventos == ["agendou 1"]
    assert resultado.status == StatusItem.SUCESSO


def test_registra_a_execucao_com_a_duracao_e_os_totais(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2), item_exemplo(3)], eventos)
    robo = RoboFalso(eventos, ja_agendados={2}, erros={3: [FalhaDefinitiva("recusou")]})

    execucao = rodar(sessoes, fila, robo)

    assert (execucao.Origem, execucao.Status) == (
        OrigemExecucao.MANUAL,
        StatusExecucao.SUCESSO_PARCIAL,
    )
    # O IGNORADO entra no total de itens, mas não é sucesso nem falha.
    assert (execucao.TotalItens, execucao.TotalSucesso, execucao.TotalFalha) == (3, 1, 1)
    assert execucao.FinalizadoEm >= execucao.IniciadoEm
    assert execucao.DuracaoSegundos == (execucao.FinalizadoEm - execucao.IniciadoEm).total_seconds()
    assert execucao.MensagemErro is None
    assert all(item.ProcessadoEm for item in execucao.Itens)


def test_fila_vazia_termina_com_sucesso_sem_abrir_o_navegador(sessoes):
    eventos = []

    @contextmanager
    def abrir_robo():
        eventos.append("abriu o navegador")
        yield RoboFalso(eventos)

    execucao = rodar(sessoes, FilaFalsa([], eventos), None, abrir_robo=abrir_robo)

    assert eventos == []
    assert (execucao.Status, execucao.TotalItens) == (StatusExecucao.SUCESSO, 0)


def test_fila_que_nao_responde_vira_falha_da_execucao(sessoes):
    fila = FilaFalsa([], [], erro=FilaIndisponivel("a API da fila não respondeu (ConnectTimeout)"))

    execucao = rodar(sessoes, fila, RoboFalso([]))

    assert execucao.Status == StatusExecucao.FALHA
    assert execucao.MensagemErro == (
        "não deu para ler a fila: a API da fila não respondeu (ConnectTimeout)"
    )
    assert execucao.FinalizadoEm is not None


def test_navegador_que_nao_abre_vira_falha_da_execucao(sessoes):
    def abrir_robo():
        raise RuntimeError("o chromedriver não foi encontrado")

    execucao = rodar(sessoes, FilaFalsa([item_exemplo(1)], []), None, abrir_robo=abrir_robo)

    assert execucao.Status == StatusExecucao.FALHA
    assert execucao.MensagemErro == "erro inesperado: o chromedriver não foi encontrado"
    assert execucao.Itens == []


def test_interrupcao_fecha_a_execucao_e_mantem_os_pacientes_ja_gravados(sessoes):
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)
    robo = RoboFalso(eventos, erros={2: [KeyboardInterrupt()]})
    id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)

    with pytest.raises(KeyboardInterrupt):
        rodar_execucao(sessoes, id_execucao, fila, lambda: nullcontext(robo))

    with sessoes() as sessao:
        execucao = sessao.get(Execucao, id_execucao)
        assert (execucao.Status, execucao.MensagemErro) == (
            StatusExecucao.FALHA,
            "execução interrompida",
        )
        assert [item.Ordem for item in execucao.Itens] == [1]


def test_uma_execucao_por_vez(sessoes):
    primeira = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)

    with pytest.raises(ExecucaoEmAndamento) as recusa:
        iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
    assert recusa.value.id_em_andamento == primeira  # a recusa diz qual está rodando

    rodar_execucao(sessoes, primeira, FilaFalsa([], []), lambda: nullcontext(RoboFalso([])))
    # A recusada não ficou registrada, mas gastou um número da sequência: o banco o
    # reservou antes de o índice recusar a linha.
    assert iniciar_execucao(sessoes, OrigemExecucao.MANUAL) == primeira + 2


def test_execucao_presa_e_encerrada_com_falha_e_libera_a_proxima(sessoes, tmp_path):
    # O processo morreu (kill -9) depois do primeiro paciente: ficou EM_ANDAMENTO.
    presa = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)
    with sessoes.begin() as sessao:
        sessao.add(
            ExecucaoItem(
                IDExecucao=presa,
                Ordem=1,
                Paciente="Paciente 1",
                Status=StatusItem.SUCESSO,
                Tentativas=1,
                ProcessadoEm=datetime.now(UTC),
            )
        )
    assert execucao_em_andamento(sessoes).IDExecucao == presa

    execucao = encerrar_execucao_presa(sessoes, presa, "encerrada à mão", tmp_path)

    assert (execucao.Status, execucao.TotalItens, execucao.TotalSucesso) == (
        StatusExecucao.FALHA,
        1,
        1,
    )
    assert execucao.MensagemErro == "encerrada à mão"
    # Não se sabe quando o processo parou: sem duração, fora da duração média.
    assert execucao.FinalizadoEm is not None
    assert execucao.DuracaoSegundos is None
    assert execucao_em_andamento(sessoes) is None
    assert iniciar_execucao(sessoes, OrigemExecucao.MANUAL) == presa + 1
    # O fim forçado fica no log da própria execução.
    [linha] = caminho_do_log(tmp_path, presa).read_text(encoding="utf-8").splitlines()
    assert json.loads(linha)["Evento"] == "ExecucaoFinalizada"


def test_sem_o_arquivo_de_log_a_execucao_ainda_termina_registrada(sessoes, tmp_path):
    id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
    eventos = []
    fila = FilaFalsa([item_exemplo(1)], eventos)
    robo = RoboFalso(eventos)
    pasta_logs = pasta_que_nao_abre(tmp_path)

    execucao = rodar_execucao(
        sessoes, id_execucao, fila, lambda: nullcontext(robo), pasta_logs=pasta_logs
    )

    assert (execucao.Status, execucao.TotalSucesso) == (StatusExecucao.SUCESSO, 1)
    assert execucao_em_andamento(sessoes) is None


def test_sem_o_arquivo_de_log_a_execucao_presa_ainda_e_encerrada(sessoes, tmp_path):
    # Ao subir, a API encerra a presa: se isso falhasse, a API não subiria.
    presa = iniciar_execucao(sessoes, OrigemExecucao.AGENDADA)

    execucao = encerrar_execucao_presa(
        sessoes, presa, "encerrada à mão", pasta_que_nao_abre(tmp_path)
    )

    assert execucao.Status == StatusExecucao.FALHA
    assert execucao_em_andamento(sessoes) is None


def test_execucao_que_terminou_nesse_meio_tempo_nao_e_encerrada(sessoes):
    # Quem ia destravar viu a execução EM_ANDAMENTO, mas o robô ainda rodava e
    # terminou antes: o SUCESSO dele não pode virar FALHA.
    id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)
    rodar_execucao(sessoes, id_execucao, FilaFalsa([], []), lambda: nullcontext())

    assert encerrar_execucao_presa(sessoes, id_execucao, "encerrada à mão") is None
    with sessoes() as sessao:
        assert sessao.get(Execucao, id_execucao).Status == StatusExecucao.SUCESSO


def test_o_log_da_execucao_conta_o_que_aconteceu_com_cada_paciente(sessoes, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    eventos = []
    fila = FilaFalsa([item_exemplo(1), item_exemplo(2)], eventos)
    erros = {1: [FalhaPassageira("a página demorou")], 2: [FalhaDefinitiva("recusou")]}
    robo = RoboFalso(eventos, erros=erros)
    id_execucao = iniciar_execucao(sessoes, OrigemExecucao.MANUAL)

    rodar_execucao(sessoes, id_execucao, fila, lambda: nullcontext(robo), 3, tmp_path)

    texto = caminho_do_log(tmp_path, id_execucao).read_text(encoding="utf-8")
    linhas = [json.loads(linha) for linha in texto.splitlines()]
    assert [(linha["Evento"], linha["Ordem"]) for linha in linhas] == [
        ("FilaLida", None),
        ("PacienteIniciado", 1),
        ("TentativaFalhou", 1),
        ("PacienteConcluido", 1),
        ("PacienteIniciado", 2),
        ("PacienteConcluido", 2),
        ("ExecucaoFinalizada", None),
    ]
    assert {linha["IDExecucao"] for linha in linhas} == {id_execucao}

    # Cada paciente fecha num único PacienteConcluido: é o que se conta para monitorar.
    sucesso, falha = [linha for linha in linhas if linha["Evento"] == "PacienteConcluido"]
    assert (sucesso["Status"], sucesso["Tentativas"]) == ("SUCESSO", 2)
    assert (falha["Status"], falha["Tentativas"], falha["Nivel"]) == ("FALHA", 1, "ERROR")
    assert (falha["MensagemErro"], falha["EvidenciaCaminho"]) == (
        "recusou",
        "evidencias/ordem-2.png",
    )
    assert sucesso["DuracaoSegundos"] >= 0

    final = linhas[-1]
    assert (final["Status"], final["TotalItens"], final["TotalSucesso"], final["TotalFalha"]) == (
        "SUCESSO_PARCIAL",
        2,
        1,
        1,
    )


def test_tentativas_menor_que_1_vira_falha_da_execucao(sessoes):
    execucao = rodar(sessoes, FilaFalsa([], []), RoboFalso([]), tentativas=0)

    assert execucao.Status == StatusExecucao.FALHA
    assert execucao.MensagemErro == "erro inesperado: tentativas deve ser pelo menos 1"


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
    assert status_da_execucao(status_dos_itens) == esperado
