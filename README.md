# hexa-saude-rpa

Robô (RPA) em Python que agenda consultas na plataforma da Clínica Hexa Saúde,
uma clínica fictícia: lê a fila de pacientes numa API, preenche e confirma cada
agendamento no site e só então tira o paciente da fila. Uma API em FastAPI
aciona o robô e mostra as execuções e as métricas; o APScheduler o executa a
cada 30 minutos.

Em construção. Este README será reescrito com as instruções de execução e as
decisões técnicas.

## Como rodar (primeira versão)

Pré-requisitos: Python 3.14, [uv](https://docs.astral.sh/uv/) e Google Chrome.

```sh
cp .env.example .env     # e preencha o PROTOCOLO
uv sync
uv run python -m app     # uma execução: agenda os pendentes da fila
uv run pytest            # os testes, sem navegador nem rede
```

O `python -m app` agenda de verdade na plataforma e tira os pacientes da fila.

Se um paciente falha por lentidão, rede ou porque a tela mudou no meio de uma
ação (outro elemento cobriu o clique, ou a página desenhou o elemento de novo),
o robô tenta de novo, recomeçando da tela, até `TENTATIVAS` vezes. Uma recusa
da plataforma não ganha nova tentativa, porque se repetiria. Cada paciente que
falha deixa um print da tela em `evidencias/`, que fica fora do Git porque a
tela mostra o protocolo.

Cada execução fica registrada no banco da `DATABASE_URL`, por padrão o arquivo
SQLite `hexa-saude.db`: a execução quando começa, cada paciente assim que
termina e, no fim, a duração, os totais e o status.

## Logs

Cada linha de log é um evento, com o `IDExecucao` e a `Ordem` do paciente. No
console, ela é legível:

```text
2026-12-11 19:30:52,068 WARNING [execução 7 · ordem 3] a tentativa 1 de 3 falhou, tentando de novo: ...
```

Cada execução grava também os seus eventos em `logs/execucao-<IDExecucao>.jsonl`
(a pasta vem da `PASTA_LOGS` e fica fora do Git), uma linha de JSON por evento:

```json
{"Hora": "2026-12-11T22:30:52.068+00:00", "Nivel": "WARNING", "Modulo": "app.execucao", "IDExecucao": 7, "Ordem": 3, "Evento": "TentativaFalhou", "Mensagem": "...", "Tentativa": 1, "MensagemErro": "..."}
```

Os eventos: `ExecucaoRegistrada` (só no console), `FilaLida`, `PacienteIniciado`,
`TentativaFalhou`, `AgendadoNaTentativaAnterior`, `JaSaiuDaFila`, `PrintNaoSalvo`,
`PacienteConcluido`, `NavegadorNaoFechou`, `ErroInesperado` e `ExecucaoFinalizada`.
Todo paciente termina num único `PacienteConcluido`, com o `Status`, as
`Tentativas` e a `DuracaoSegundos`; a falha vem com a `MensagemErro`, o print e,
se for um erro inesperado, o `Traceback`.

O JSON está pronto para uma ferramenta de monitoramento. Sem uma, o `jq` já
responde perguntas como "quais pacientes falharam?":

```sh
jq 'select(.Evento == "PacienteConcluido" and .Status == "FALHA")' logs/execucao-7.jsonl
```

## Premissas

O enunciado deixa alguns pontos em aberto. As escolhas feitas até aqui:

- **Linha de comando:** a execução pedida pelo `python -m app` é registrada com
  a origem `MANUAL`, como a pedida pela API.
- **Fila vazia:** a execução termina com `SUCESSO` e `TotalItens` 0, sem abrir o
  navegador.
- **`IGNORADO`:** o paciente cuja consulta já estava na tabela, de uma execução
  que caiu antes de tirá-lo da fila; o robô só o tira da fila. Ele entra em
  `TotalItens`, mas não em `TotalSucesso` nem em `TotalFalha`.
- **Execução que não chega ao fim:** se a fila não responde, o navegador não
  abre ou o processo é interrompido, a execução termina com `FALHA` e o motivo
  em `MensagemErro`. Os pacientes já processados continuam registrados.
- **Uma execução por vez:** quem garante é o banco, com um índice único que só
  vale para as execuções `EM_ANDAMENTO`. Uma segunda execução é recusada, mesmo
  que as duas sejam pedidas no mesmo instante, e a recusada não é registrada.
- **Datas e horas:** guardadas em UTC.
- **Estrutura do banco:** criada pelo `create_all` do SQLAlchemy ao abrir o
  banco, que só cria as tabelas que faltam. Sem migrations.
