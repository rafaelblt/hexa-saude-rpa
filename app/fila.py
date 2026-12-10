"""Cliente da API da fila: os pacientes pendentes e a remoção de cada um."""

from dataclasses import dataclass
from datetime import date, time

import httpx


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


class ErroFila(Exception):
    """A API da fila respondeu com erro."""


class ItemJaRemovido(ErroFila):
    """O item já tinha saído da fila (HTTP 409)."""


class ClienteFila:
    """Fala com a API da fila do protocolo do candidato."""

    def __init__(self, http: httpx.Client, protocolo: str):
        self._http = http
        self._rota = f"/api/listagem-paciente-candidato/{protocolo}"

    def pendentes(self) -> list[ItemFila]:
        resposta = self._http.get(self._rota)
        _verificar(resposta)
        return [ItemFila.da_api(dados) for dados in resposta.json()["Itens"]]

    def remover(self, ordem: int) -> None:
        resposta = self._http.put(f"{self._rota}/remover/{ordem}")
        if resposta.status_code == 409:
            raise ItemJaRemovido(_mensagem(resposta))
        _verificar(resposta)


def _verificar(resposta: httpx.Response) -> None:
    # A mensagem de erro nunca leva a URL, que contém o protocolo.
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
