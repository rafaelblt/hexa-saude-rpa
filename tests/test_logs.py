"""Os logs como eventos: o arquivo de cada execução e o contexto em cada linha."""

import json
import logging
import threading

import pytest

from app.logs import caminho_do_log, evento, log_da_execucao, log_do_paciente
from tests.exemplos import pasta_que_nao_abre

log = logging.getLogger("app.teste")


@pytest.fixture(autouse=True)
def logs_a_partir_de_info(caplog):
    caplog.set_level(logging.INFO)


def ler_eventos(caminho) -> list[dict]:
    return [json.loads(linha) for linha in caminho.read_text(encoding="utf-8").splitlines()]


def test_cada_linha_do_arquivo_e_um_evento_com_a_execucao_e_o_paciente(tmp_path):
    with log_da_execucao(7, tmp_path):
        log.info("fora de um paciente", extra=evento("FilaLida", Pendentes=1))
        with log_do_paciente(3):
            log.warning("demorou", extra=evento("TentativaFalhou", Tentativa=1))

    primeiro, segundo = ler_eventos(caminho_do_log(tmp_path, 7))
    assert primeiro["Evento"] == "FilaLida"
    assert (primeiro["IDExecucao"], primeiro["Ordem"], primeiro["Pendentes"]) == (7, None, 1)
    esperado = {
        "Nivel": "WARNING",
        "Modulo": "app.teste",
        "IDExecucao": 7,
        "Ordem": 3,
        "Evento": "TentativaFalhou",
        "Mensagem": "demorou",
        "Tentativa": 1,
    }
    assert {campo: segundo[campo] for campo in esperado} == esperado
    assert segundo["Hora"].endswith("+00:00")


def test_o_arquivo_so_tem_as_linhas_da_execucao(tmp_path):
    def outra_thread():  # como a da API, que registra logs enquanto o robô roda
        log.info("uma requisição qualquer")

    with log_da_execucao(7, tmp_path):
        thread = threading.Thread(target=outra_thread)
        thread.start()
        thread.join()
        log.info("do robô")
    log.info("depois da execução")

    assert [e["Mensagem"] for e in ler_eventos(caminho_do_log(tmp_path, 7))] == ["do robô"]


def test_erro_inesperado_leva_o_traceback(tmp_path):
    with log_da_execucao(7, tmp_path):
        try:
            raise KeyError("defeito")
        except KeyError:
            log.exception("erro inesperado", extra=evento("ErroInesperado"))

    [linha] = ler_eventos(caminho_do_log(tmp_path, 7))
    assert "KeyError: 'defeito'" in linha["Traceback"]


def test_a_ordem_sai_junto_com_o_paciente(tmp_path):
    with log_da_execucao(7, tmp_path):
        with log_do_paciente(3):
            log.info("dentro do paciente")
        log.info("fora do paciente")

    eventos = ler_eventos(caminho_do_log(tmp_path, 7))
    assert [(e["Mensagem"], e["Ordem"]) for e in eventos] == [
        ("dentro do paciente", 3),
        ("fora do paciente", None),
    ]


def test_sem_o_arquivo_avisa_e_os_logs_seguem_no_console(tmp_path, caplog):
    pasta = pasta_que_nao_abre(tmp_path)

    with log_da_execucao(7, pasta):  # não levanta: a execução segue
        log.info("do robô")

    assert [(r.levelname, getattr(r, "Evento", None)) for r in caplog.records] == [
        ("WARNING", "ArquivoDeLogNaoAbriu"),
        ("INFO", None),
    ]
    assert not pasta.exists()
