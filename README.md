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
uv run uvicorn app.servidor:criar_app --factory  # a API, em http://127.0.0.1:8000
uv run pytest                                    # os testes, sem navegador nem rede
```

O robô agenda de verdade na plataforma e tira os pacientes da fila.

Se um paciente falha por lentidão, rede ou porque a tela mudou no meio de uma
ação (outro elemento cobriu o clique, ou a página desenhou o elemento de novo),
o robô tenta de novo, recomeçando da tela, até `TENTATIVAS` vezes. Uma recusa
da plataforma não ganha nova tentativa, porque se repetiria. Cada paciente que
falha deixa um print da tela em `evidencias/`, que fica fora do Git porque a
tela mostra o protocolo.

Cada execução fica registrada no banco da `DATABASE_URL`, por padrão o arquivo
SQLite `hexa-saude.db` (no Docker, o PostgreSQL): a execução quando começa,
cada paciente assim que termina e, no fim, a duração, os totais e o status.

## Com Docker

O `compose.yaml` sobe a API, com o agendador e o Chromium, e o PostgreSQL onde
ficam as execuções. Pré-requisito: Docker com o Compose.

```sh
cp .env.example .env         # e preencha o PROTOCOLO
docker compose up --build    # a API, em http://127.0.0.1:8000/docs
```

- Do `.env`, o compose passa ao container só a URL da plataforma, o protocolo e
  o ritmo do robô (`ESPERA_SEGUNDOS`, `TENTATIVAS` e `INTERVALO_MINUTOS`). O
  banco, o Chromium e as pastas são do container. Sem o protocolo, o compose
  nem sobe.
- A API só atende nesta máquina, em `127.0.0.1`: ela não tem autenticação, e o
  `POST` dispara o robô.
- Os prints e os logs de cada execução ficam no volume `dados`; o
  `docker compose cp api:/dados ./dados` os copia para a máquina. O console
  sai em `docker compose logs -f api`.
- O `docker compose down` para tudo e mantém o banco; com `-v`, apaga também o
  banco, os prints e os logs.
- O `docker stop` espera até 2 minutos a execução em andamento terminar.

## API

A API é o jeito principal de usar o robô. A documentação Swagger fica na
própria API, em http://127.0.0.1:8000/docs. Os contratos estão em PascalCase,
como no enunciado, e os erros vêm como `{"Mensagem": "..."}`, no mesmo formato
da API da plataforma.

| Rota | O que faz |
| --- | --- |
| `POST /execucoes` | Dispara uma execução, com Origem `MANUAL`, e responde na hora com 202 e o `IDExecucao`; o robô roda em seguida, numa thread. 409 se já houver uma execução em andamento. |
| `GET /execucoes` | O histórico, da execução mais nova para a mais antiga, sem os pacientes. `?Limite=N` devolve só as N últimas (padrão: 50). |
| `GET /execucoes/{IDExecucao}` | Uma execução, com os pacientes processados, na ordem da fila. 404 se ela não existe. |
| `GET /metricas` | O total de execuções, os pacientes com sucesso, falha e ignorados, a taxa de sucesso, a duração média, a última execução e a próxima execução agendada. |

Para disparar uma execução e acompanhá-la:

```sh
curl -X POST http://127.0.0.1:8000/execucoes
# {"IDExecucao":4,"Status":"EM_ANDAMENTO"}
curl http://127.0.0.1:8000/execucoes/4
curl http://127.0.0.1:8000/metricas
```

## Execução agendada

O APScheduler sobe e para junto com a API. Ele roda o robô assim que a API
sobe e depois a cada 30 minutos, com Origem `AGENDADA`; o intervalo vem da
`INTERVALO_MINUTOS`. É o `BackgroundScheduler`: ele tem a sua própria thread e
roda o robô numa thread do seu pool, sem travar a API. Ao parar a API, ele
espera a execução agendada que estiver rodando terminar e registrar o fim.

## Linha de comando

Para o desenvolvimento, o `uv run python -m app <comando>` reúne a execução e o
que ajuda a testar o robô. Sem comando, mostra a ajuda; `-h` depois de um comando mostra as opções
dele.

| Comando | O que faz |
| --- | --- |
| `api [--porta N] [--host H]` | Sobe a API e o agendador, o mesmo que o `uvicorn` de "Como rodar", até o Ctrl+C. O Swagger fica em `/docs`. |
| `executar [--janela]` | Uma execução de verdade: agenda os pendentes e os tira da fila. Com `--janela`, o Chrome abre com janela, para acompanhar o robô. |
| `fila [--todos]` | Os pacientes pendentes na fila; com `--todos`, também os que já saíram. |
| `resetar [--manter-agendamentos]` | Devolve os pacientes à fila, para testar de novo. A plataforma apaga junto as consultas agendadas do protocolo; com `--manter-agendamentos`, elas ficam, e a próxima execução marca os pacientes como `IGNORADO`. Pede confirmação (`-s` não pede). |
| `execucoes [ID] [-n N]` | As últimas execuções do banco. Com um `IDExecucao`, os pacientes dela, com a mensagem e o print de cada falha. |
| `destravar` | Encerra com `FALHA` a execução que ficou `EM_ANDAMENTO` porque o processo parou sem registrar o fim, e que recusaria as próximas. Pede confirmação (`-s` não pede). |

Um teste do zero: `resetar`, `fila` (10 pendentes), `executar`, `execucoes`
e `fila` de novo (vazia). Como o `resetar` apaga as consultas, depois dele é
preciso rodar o robô até o fim: a entrega exige a fila vazia e as consultas
agendadas.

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
`PacienteConcluido`, `NavegadorNaoFechou`, `ErroInesperado`, `ExecucaoFinalizada` e
`ExecucaoAgendadaIgnorada` (só no console).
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

- **Execução assíncrona:** o `POST /execucoes` registra a execução e responde
  com 202 antes de o robô começar. O robô roda numa tarefa em segundo plano do
  FastAPI, que vai para uma thread porque o robô é síncrono, e a API continua
  atendendo enquanto isso.
- **Linha de comando:** a execução pedida pelo `python -m app executar` é
  registrada com a origem `MANUAL`, como a pedida pela API.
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
  que as duas sejam pedidas no mesmo instante: pela API, com 409; pelo job,
  ignorada, com o evento `ExecucaoAgendadaIgnorada` no log. A recusada não vira
  registro em `Execucao`: o enunciado não tem um status para ela, e registrá-la
  como `FALHA` distorceria as métricas. No PostgreSQL, a recusada gasta um
  número da sequência, e o `IDExecucao` pula um; no SQLite, não.
- **Taxa de sucesso:** é o percentual de sucesso entre os pacientes que o robô
  tentou agendar, `sucesso / (sucesso + falha) × 100`, somando todas as
  execuções. Os `IGNORADO` ficam fora da conta, porque já estavam agendados e
  não são acerto nem erro do robô; o `/metricas` os mostra à parte. Sem nenhum
  paciente tentado, a taxa vem vazia (`null`), e não 0.
- **Duração média:** é a média das execuções com duração conhecida. As que
  ainda estão em andamento e as interrompidas ficam fora.
- **Primeira execução agendada:** vem assim que a API sobe, e as seguintes a
  cada intervalo. Depois de uma queda, os pacientes que ficaram na fila são
  agendados logo, e não até 30 minutos depois. Rodar de novo é seguro: o robô
  confere a tabela antes de agendar, e só há uma execução por vez. Com a fila
  vazia, a execução termina em menos de um segundo, sem abrir o navegador. Com
  pacientes na fila, um `POST /execucoes` logo depois de subir recebe 409 até
  ela terminar. Uma execução agendada que atrasa (a API demorando a subir, a
  máquina que dormiu) roda mesmo assim, em vez de ser pulada.
- **Execução presa:** se o processo para sem conseguir registrar o fim (um
  `docker stop` que passa do prazo, um `kill -9`, uma queda de energia), a
  execução fica `EM_ANDAMENTO` e recusa as próximas. Ao subir, a API a encerra
  com `FALHA` e a mensagem "interrompida: a API parou antes do fim", contando
  os pacientes já registrados, antes de ligar o agendador, para que a primeira
  execução agendada não seja recusada. Ela pode fazer isso sem perguntar: nesse
  momento nenhum robô dela está rodando, e só existe uma execução por vez.
- **Quem roda o robô é a API.** A linha de comando é para o desenvolvimento e
  não deve rodar o robô contra o mesmo banco enquanto a API está no ar. Nela, o
  `python -m app destravar` encerra a execução presa à mão. Ele pergunta antes,
  porque só quem opera sabe se ainda há um robô rodando, e não mexe na execução
  se ela terminar enquanto a pergunta está na tela.
- **Duração da execução presa:** fica vazia. Não se sabe quando o processo
  parou, e o tempo até o encerramento, que pode ser de dias, distorceria a
  duração média.
- **Datas e horas:** guardadas em UTC.
- **Estrutura do banco:** criada pelo `create_all` do SQLAlchemy ao abrir o
  banco, que só cria as tabelas que faltam. Sem migrations.
- **Container como root:** assim, o BotCity já abre o Chromium com
  `--no-sandbox`, que é como o Chrome costuma rodar em container. O container
  tem um processo só e abre só a plataforma.
