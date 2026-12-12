"""Cliente da API da fila: os pacientes pendentes e a remoção de cada um."""

from dataclasses import dataclass
from datetime import date, time

import httpx

from app.erros import FalhaDefinitiva, FalhaPassageira


@dataclass(frozen=True)
class ItemFila:
    """Um paciente da fila, com a consulta que precisa ser agendada."""

    ordem: int
    paciente: str
    data: date
    hora: time
    crm_medico: str
    medico: str
    tipo_consulta: str

    @classmethod
    def da_api(cls, dados: dict) -> ItemFila:
        """Converte um item como a API devolve, em PascalCase."""
        return cls(
            ordem=dados["Ordem"],
            paciente=dados["Paciente"],
            data=date.fromisoformat(dados["Data"]),
            hora=time.fromisoformat(dados["Hora"]),
            crm_medico=dados["CrmMedico"],
            medico=dados["Medico"],
            tipo_consulta=dados["TipoConsulta"],
        )


class ErroFila(FalhaDefinitiva):
    """A API da fila recusou o pedido (4xx); repetir dá no mesmo."""


class ItemJaRemovido(ErroFila):
    """O item já tinha saído da fila (HTTP 409)."""


class FilaIndisponivel(FalhaPassageira):
    """A API da fila não respondeu, ou deu erro no servidor (5xx); pode passar sozinho."""


class ClienteFila:
    """Fala com a API da fila do protocolo do candidato."""

    def __init__(self, http: httpx.Client, protocolo: str):
        self._http = http
        self._rota = f"/api/listagem-paciente-candidato/{protocolo}"

    def pendentes(self) -> list[ItemFila]:
        resposta = self._chamar("GET", self._rota)
        _verificar(resposta)
        return [ItemFila.da_api(dados) for dados in resposta.json()["Itens"]]

    def remover(self, ordem: int) -> None:
        resposta = self._chamar("PUT", f"{self._rota}/remover/{ordem}")
        if resposta.status_code == 409:
            raise ItemJaRemovido(_mensagem(resposta))
        _verificar(resposta)

    # ---------- só para o desenvolvimento, pela linha de comando ----------

    def removidos(self) -> list[ItemFila]:
        """Os pacientes que já saíram da fila. A API só os lista com incluir_removidos."""
        resposta = self._chamar("GET", self._rota, params={"incluir_removidos": "true"})
        _verificar(resposta)
        return [ItemFila.da_api(dados) for dados in resposta.json()["Itens"] if dados["Removido"]]

    def resetar(self, manter_agendamentos: bool = False) -> list[ItemFila]:
        """Devolve os 10 pacientes à fila e apaga as consultas agendadas do protocolo,
        a não ser que receba manter_agendamentos. Devolve a fila como ficou."""
        params = {"manter_agendamentos": "true"} if manter_agendamentos else None
        resposta = self._chamar("PUT", f"{self._rota}/resetar", params=params)
        _verificar(resposta)
        return [ItemFila.da_api(dados) for dados in resposta.json()["Itens"]]

    def _chamar(self, metodo: str, rota: str, params: dict | None = None) -> httpx.Response:
        try:
            return self._http.request(metodo, rota, params=params)
        except httpx.TransportError as erro:  # sem resposta: conexão, DNS, tempo esgotado
            # Só o nome do erro: a mensagem completa poderia trazer a URL, que contém o protocolo.
            raise FilaIndisponivel(f"a API da fila não respondeu ({type(erro).__name__})") from None


def _verificar(resposta: httpx.Response) -> None:
    """Os erros da API, um a um. A mensagem nunca leva a URL, que contém o protocolo.

    - 404 (protocolo ou item inexistente) e 422 (pedido inválido) se repetiriam:
      ErroFila, sem nova tentativa.
    - 409 (item já removido) é tratado em remover, porque não é falha.
    - 5xx é o servidor com problema, que pode passar: FilaIndisponivel.
    """
    if resposta.is_server_error:
        raise FilaIndisponivel(f"HTTP {resposta.status_code}: {_mensagem(resposta)}")
    if resposta.is_error:
        raise ErroFila(f"HTTP {resposta.status_code}: {_mensagem(resposta)}")


def _mensagem(resposta: httpx.Response) -> str:
    """A "Mensagem" que a API devolve nos erros; sem ela, o começo do corpo."""
    try:
        corpo = resposta.json()
    except ValueError:  # o corpo não é JSON, por exemplo uma página de erro do servidor
        corpo = None
    if isinstance(corpo, dict) and "Mensagem" in corpo:
        return corpo["Mensagem"]
    return resposta.text[:200]
