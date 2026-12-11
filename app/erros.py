"""As falhas que o robô reconhece. A execução decide por elas o que fazer.

- FalhaDefinitiva: a tela ou a API recusou, e tentar de novo daria no mesmo.
- FalhaPassageira: lentidão, rede ou a tela mudando no meio de uma ação, o que
  pode passar sozinho. Ganha uma nova tentativa, até o limite configurado.

As duas vão para o log numa linha, com a mensagem. Qualquer outra exceção é
um defeito do robô: falha sem nova tentativa e vai para o log com o
traceback, que é onde ele ajuda.
"""


class FalhaDefinitiva(Exception):
    """A tela ou a API recusou: uma nova tentativa daria no mesmo."""


class FalhaPassageira(Exception):
    """Lentidão ou rede: a mesma ação pode dar certo numa nova tentativa."""


def primeira_linha(texto: str) -> str:
    """A primeira linha de uma mensagem de erro. O Selenium junta às mensagens o
    stacktrace do navegador, que só ajuda no traceback do log."""
    linhas = texto.strip().splitlines()
    return linhas[0] if linhas else ""
