"""Uma réplica local da plataforma, para testar o robô com o Chrome de verdade.

Tem só o que o robô usa: a página inicial com o modal do protocolo, a tela de
agendamento (formulário, combos, popup de confirmação e tabela "Consultas
agendadas") e as duas rotas da API da fila que a execução chama. Os ids, as
mensagens e as regras seguem o que a plataforma mostra. Tudo fica em memória,
num servidor que sobe numa porta livre e some no fim do teste.

Ela não substitui a plataforma: prova que o robô funciona contra o que se sabe da
página. Em troca, provoca as falhas que a plataforma real não deixa provocar,
ligadas pelos atributos de falha da `Replica`.
"""

import asyncio
import json
import secrets
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.fila import ItemFila

# Inventado, só da réplica: o protocolo de verdade nunca vai para os testes.
PROTOCOLO = "00000000-0000-4000-8000-000000000000"

# Uma parte dos médicos e dos tipos da plataforma, com os mesmos CRMs e Ids.
MEDICOS = {
    "123456-SP": "Dra. Helena Martins",
    "667788-MG": "Dra. Natália Ferraz",
    "112233-SP": "Dr. Eduardo Fontes",
    "567890-SP": "Dra. Juliana Prado",
}
TIPOS_CONSULTA = {
    1: "Primeira Consulta",
    2: "Retorno",
    3: "Teleconsulta",
    6: "Consulta de Urgência",
}

_PAGINAS = Path(__file__).parent


@dataclass
class Replica:
    """O estado da réplica, que os testes preparam antes e conferem depois."""

    url: str = ""  # preenchido quando o servidor sobe
    fila: list[ItemFila] = field(default_factory=list)  # pendentes e removidos
    removidos: set[int] = field(default_factory=set)  # as ordens que já saíram da fila
    consultas: list[dict] = field(default_factory=list)  # como no JSON da página
    sessoes: set[str] = field(default_factory=set)

    # ---------- as falhas, ligadas pelos testes ----------

    # Tudo demora: o servidor para responder, e a tela para abrir o modal, as
    # listas e o popup. Abaixo da espera do robô, ele tem de esperar sem falhar.
    atraso_segundos: float = 0
    # As próximas aberturas da tela de agendamento dão 503, como um servidor
    # sobrecarregado. Cada uma consome uma.
    agendamento_fora_do_ar: int = 0
    # O servidor grava a consulta e devolve uma página de erro, como uma queda
    # entre gravar e responder. Cada confirmação consome uma.
    erro_depois_de_gravar: int = 0

    def pendentes(self) -> list[ItemFila]:
        return [item for item in self.fila if item.ordem not in self.removidos]

    def gravar_consulta(self, item: ItemFila) -> dict:
        """Grava a consulta do item, como se alguém já a tivesse agendado."""
        data, hora = item.data.isoformat(), f"{item.hora:%H:%M}"
        return self.gravar(item.paciente, data, hora, item.crm_medico, item.tipo_consulta)

    def gravar(self, paciente: str, data: str, hora: str, crm: str, tipo: str) -> dict:
        consulta = {
            "Id": len(self.consultas) + 1,
            "Paciente": paciente,
            "Data": data,
            "Hora": hora,
            "CrmMedico": crm,
            "Medico": MEDICOS[crm],
            "TipoConsulta": tipo,
        }
        self.consultas.append(consulta)
        return consulta


@contextmanager
def subir_replica() -> Iterator[Replica]:
    """Sobe uma réplica vazia numa porta livre e a derruba no fim do `with`."""
    replica = Replica()
    # O socket já fica escutando antes do servidor rodar: um pedido que chegue
    # antes espera na fila do sistema, e o teste não precisa esperar a subida.
    soquete = socket.create_server(("127.0.0.1", 0))
    replica.url = f"http://127.0.0.1:{soquete.getsockname()[1]}"
    servidor = uvicorn.Server(
        uvicorn.Config(
            criar_app(replica), log_level="warning", access_log=False, timeout_graceful_shutdown=1
        )
    )
    linha = threading.Thread(target=servidor.run, kwargs={"sockets": [soquete]}, daemon=True)
    linha.start()
    try:
        yield replica
    finally:
        servidor.should_exit = True
        linha.join(timeout=5)
        soquete.close()


def criar_app(replica: Replica) -> FastAPI:
    app = FastAPI()

    async def atrasar() -> None:
        # O atraso simulado do servidor; não tem nada a ver com as esperas do robô.
        await asyncio.sleep(replica.atraso_segundos)

    def tem_sessao(request: Request) -> bool:
        return request.cookies.get("sessao") in replica.sessoes

    # ---------- entrada com o protocolo ----------

    @app.get("/")
    async def inicio() -> HTMLResponse:
        await atrasar()
        return _pagina("inicio.html", {"Atraso": _ms(replica.atraso_segundos), "Erro": None})

    @app.post("/acesso")
    async def acesso(request: Request) -> Response:
        await atrasar()
        if (await _formulario(request)).get("Protocolo") != PROTOCOLO:
            # Como a plataforma: volta à página inicial, com o modal aberto e a mensagem.
            erro = "Protocolo não encontrado. Confira o código recebido por e-mail."
            return _pagina("inicio.html", {"Atraso": _ms(replica.atraso_segundos), "Erro": erro})
        sessao = secrets.token_hex(8)
        replica.sessoes.add(sessao)
        resposta = RedirectResponse("/agendamento", status_code=303)
        resposta.set_cookie("sessao", sessao)
        return resposta

    # ---------- tela de agendamento ----------

    @app.get("/agendamento")
    async def agendamento(request: Request) -> Response:
        await atrasar()
        if replica.agendamento_fora_do_ar:
            replica.agendamento_fora_do_ar -= 1
            return HTMLResponse("<h1>503 Serviço indisponível</h1>", status_code=503)
        if not tem_sessao(request):
            return RedirectResponse("/#agendar", status_code=303)  # como a plataforma
        return _tela_de_agendamento(replica, resultado=None)

    @app.post("/agendamento")
    async def agendar(request: Request) -> Response:
        await atrasar()
        if not tem_sessao(request):
            return RedirectResponse("/#agendar", status_code=303)
        dados = await _formulario(request)
        crm, data, hora = dados.get("CrmMedico"), dados.get("Data"), dados.get("Hora")
        ocupado = next(
            (
                consulta
                for consulta in replica.consultas
                if (consulta["CrmMedico"], consulta["Data"], consulta["Hora"]) == (crm, data, hora)
            ),
            None,
        )
        if ocupado:
            mensagem = f"O médico já tem consulta neste horário (paciente {ocupado['Paciente']})"
            return _tela_de_agendamento(replica, {"Sucesso": False, "Mensagem": mensagem})
        tipo = TIPOS_CONSULTA[int(dados["TipoConsultaId"])]
        consulta = replica.gravar(dados["Paciente"], data, hora, crm, tipo)
        if replica.erro_depois_de_gravar:
            replica.erro_depois_de_gravar -= 1
            return HTMLResponse("<h1>502 Bad Gateway</h1>", status_code=502)
        mensagem = f"Consulta nº {consulta['Id']} agendada para {consulta['Paciente']}."
        return _tela_de_agendamento(replica, {"Sucesso": True, "Mensagem": mensagem})

    # ---------- API da fila: só o que a execução chama ----------

    rota_da_fila = "/api/listagem-paciente-candidato/{protocolo}"

    @app.get(rota_da_fila)
    async def pendentes(protocolo: str) -> JSONResponse:
        if protocolo != PROTOCOLO:
            return JSONResponse({"Mensagem": "Protocolo não encontrado"}, status_code=404)
        itens = [_item_da_api(item) for item in replica.pendentes()]
        return JSONResponse({"Pendentes": len(itens), "Itens": itens})

    @app.put(rota_da_fila + "/remover/{ordem}")
    async def remover(protocolo: str, ordem: int) -> JSONResponse:
        item = next((item for item in replica.fila if item.ordem == ordem), None)
        if protocolo != PROTOCOLO or item is None:
            return JSONResponse({"Mensagem": "Item não encontrado"}, status_code=404)
        if ordem in replica.removidos:
            return JSONResponse({"Mensagem": f"Item {ordem} já foi removido"}, status_code=409)
        replica.removidos.add(ordem)
        return JSONResponse(_item_da_api(item) | {"Removido": True})

    return app


def _tela_de_agendamento(replica: Replica, resultado: dict | None) -> HTMLResponse:
    """A tela monta tudo pelo JavaScript, a partir deste estado, como a plataforma."""
    return _pagina(
        "agendamento.html",
        {
            "Hoje": date.today().isoformat(),
            "Atraso": _ms(replica.atraso_segundos),
            "Medicos": [{"Crm": crm, "Nome": nome} for crm, nome in MEDICOS.items()],
            "TiposConsulta": [{"Id": i, "Descricao": d} for i, d in TIPOS_CONSULTA.items()],
            "Agendamentos": replica.consultas,
            "Resultado": resultado,
        },
    )


def _pagina(nome: str, estado: dict) -> HTMLResponse:
    """A página com o estado num JSON, no lugar de __ESTADO__."""
    # "</" fecharia a tag <script> no meio do JSON.
    em_json = json.dumps(estado, ensure_ascii=False).replace("</", "<\\/")
    return HTMLResponse((_PAGINAS / nome).read_text().replace("__ESTADO__", em_json))


async def _formulario(request: Request) -> dict[str, str]:
    """O formulário enviado pelo navegador (application/x-www-form-urlencoded). O
    parse_qs da biblioteca padrão basta; o Form do FastAPI pediria o python-multipart."""
    corpo = (await request.body()).decode()
    return {campo: valores[0] for campo, valores in parse_qs(corpo).items()}


def _item_da_api(item: ItemFila) -> dict:
    return {
        "Ordem": item.ordem,
        "Paciente": item.paciente,
        "Data": item.data.isoformat(),
        "Hora": f"{item.hora:%H:%M}",
        "CrmMedico": item.crm_medico,
        "Medico": item.medico,
        "TipoConsulta": item.tipo_consulta,
        "Removido": False,
    }


def _ms(segundos: float) -> int:
    return int(segundos * 1000)
