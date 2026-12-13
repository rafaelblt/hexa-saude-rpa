# hexa-saude-rpa

Robô (RPA) em Python que agenda consultas na plataforma da Clínica Hexa Saúde,
uma clínica fictícia. Ele lê a fila de pacientes numa API, preenche e confirma
cada agendamento no site, como uma pessoa faria, e só então tira o paciente da
fila. Uma API em FastAPI aciona o robô e mostra as execuções e as métricas; o
APScheduler o executa a cada 30 minutos. Cada execução e cada paciente ficam
registrados no PostgreSQL.

| Pedido no enunciado | Onde está |
| --- | --- |
| RF01: robô de agendamento | `app/robo.py` (a tela, com o BotCity), `app/fila.py` (a API da fila) e `app/execucao.py` (o caminho de cada paciente) |
| RF02: API de orquestração | `app/api.py`, com o Swagger em `/docs` |
| RF03: execução a cada 30 minutos | `app/agendador.py`; uma execução por vez, garantida pelo banco |
| RF04: registro das execuções | `app/banco.py`, com o modelo de dados do enunciado |
| D1: Docker com o navegador | `Dockerfile` e `compose.yaml`, com o Chromium headless no container; o CI sobe o compose a cada push |
| D2: PostgreSQL no Docker | `compose.yaml`, com o PostgreSQL 19 |
| D3: evidências e retentativa | o print da tela e o HTML da página de cada paciente que falha; `TENTATIVAS` por paciente |
| D4: testes automatizados | `tests/`: com dublês, sem navegador nem rede, e o robô no Chrome contra uma réplica local da plataforma, todos num PostgreSQL descartável; o CI repete a cada push |

## Como rodar

**Ao subir, a API já roda o robô uma vez,** e ele agenda de verdade os
pacientes que estiverem na fila do protocolo.

### Com Docker

Pré-requisito: Docker com o Compose.

```sh
cp .env.example .env         # e preencha o PROTOCOLO
docker compose up --build    # a API, em http://127.0.0.1:8000/docs
```

O compose sobe a API, com o agendador e o Chromium, e o PostgreSQL onde ficam
as execuções. O primeiro build baixa o Chromium e leva alguns minutos.

- **Do `.env`, o container recebe só** a URL da plataforma, o protocolo e o
  ritmo do robô (`ESPERA_SEGUNDOS`, `TENTATIVAS` e `INTERVALO_MINUTOS`). O
  banco, o Chromium e as pastas são do container, e um `.env` feito para rodar
  sem Docker não os muda. Sem o protocolo, o compose nem sobe.
- **A API só atende nesta máquina,** em `127.0.0.1`: ela não tem autenticação,
  e o `POST` dispara o robô.
- **Para saber se a API está pronta,** o `docker compose ps` mostra `healthy`
  quando o `GET /saude` responde. O `docker compose up --build --wait` sobe em
  segundo plano e só volta quando ela fica pronta.
- **As evidências e os logs de cada execução** ficam no volume `dados`. O
  `docker compose cp api:/dados ./dados` os copia para a máquina, e o console
  sai em `docker compose logs -f api`.
- **Para parar,** `docker compose down`, que mantém o banco; com `-v`, apaga
  também o banco, as evidências e os logs. O `docker stop` espera até 2
  minutos a execução em andamento terminar.

### A API fora do Docker

Pré-requisitos: Python 3.14, [uv](https://docs.astral.sh/uv/), Google Chrome e
Docker com o Compose, só para o PostgreSQL. O chromedriver certo é baixado pelo
Selenium Manager na primeira execução.

```sh
cp .env.example .env                             # e preencha o PROTOCOLO
uv sync
docker compose up -d banco                       # só o PostgreSQL, em 127.0.0.1:5433
uv run uvicorn app.servidor:criar_app --factory  # a API, em http://127.0.0.1:8000/docs
```

Assim, as execuções ficam no PostgreSQL do compose, o mesmo banco da API no
Docker, e as evidências em `evidencias/` e os logs em `logs/`, fora do Git. O
banco publica a porta 5433, e não a 5432, para não brigar com um PostgreSQL que
já rode na máquina.

### Configuração

Tudo vem de variáveis de ambiente ou do `.env`, que fica fora do Git. O
`.env.example` traz cada uma comentada.

| Variável | Padrão | O que é |
| --- | --- | --- |
| `URL_PLATAFORMA` | (obrigatória) | O endereço da plataforma, `https://hexasaude.kogui.com.br`. |
| `PROTOCOLO` | (obrigatória) | O protocolo (GUID) recebido por e-mail, que dá acesso à fila. |
| `HEADLESS` | `true` | O Chrome sem janela; `false` abre a janela, para acompanhar o robô. |
| `ESPERA_SEGUNDOS` | `10` | O tempo máximo de espera por um elemento da tela ou uma resposta da API da fila. |
| `TENTATIVAS` | `3` | Quantas vezes tentar cada paciente, só nas falhas passageiras. |
| `INTERVALO_MINUTOS` | `30` | De quantos em quantos minutos o agendador roda o robô. |
| `PASTA_EVIDENCIAS` | `evidencias` | Onde ficam o print e o HTML da página de cada paciente que falha. |
| `PASTA_LOGS` | `logs` | Onde fica o log de cada execução, em JSON. |
| `DATABASE_URL` | `postgresql+psycopg://hexa:hexa@127.0.0.1:5433/hexa` | O PostgreSQL. O padrão é o do compose, publicado nesta máquina; no container, a API usa o mesmo banco pela rede do compose. |
| `CHROME_BIN`, `CHROMEDRIVER` | (vazios) | Opcionais: outro Chrome e outro chromedriver. O Docker os usa para o Chromium. |

A `URL_PLATAFORMA` e o `PROTOCOLO` não podem ficar vazios, a `ESPERA_SEGUNDOS`
precisa ser maior que zero, e as `TENTATIVAS` e o `INTERVALO_MINUTOS`, pelo
menos 1: com outro valor, o programa recusa a configuração e não sobe.

## Como usar

### API

A API é o jeito principal de usar o robô. A documentação Swagger fica na
própria API, em <http://127.0.0.1:8000/docs>, e o endereço da API sozinho,
<http://127.0.0.1:8000/>, leva até ela. Os contratos estão em PascalCase,
como no enunciado, e os erros vêm como `{"Mensagem": "..."}`, no mesmo formato
da API da plataforma. Também como nela, o 422 de um parâmetro inválido traz os
`Erros`, um por campo:
`{"Mensagem": "...", "Erros": [{"Campo": "Limite", "Mensagem": "..."}]}`. Um
erro inesperado responde 500 com uma `Mensagem` genérica, sem o texto da
exceção, que fica no log da API.

| Rota | O que faz |
| --- | --- |
| `POST /execucoes` | Dispara uma execução, com Origem `MANUAL`, e responde na hora com 202 e o `IDExecucao`; o robô roda em seguida, numa thread. 409 se já houver uma execução em andamento, com o `IDExecucaoEmAndamento` dela. |
| `GET /execucoes` | O histórico, da execução mais nova para a mais antiga, sem os pacientes. `?Limite=N` devolve só as N últimas, de 1 a 500 (padrão: 50). |
| `GET /execucoes/{IDExecucao}` | Uma execução, com os pacientes processados, na ordem da fila: status, tentativas, mensagem de erro e o caminho do print. 404 se ela não existe. |
| `GET /metricas` | As métricas de todas as execuções (abaixo). |
| `GET /saude` | 200 com `{"Status": "OK"}` se o banco responde a um `SELECT 1`; 503 com a `Mensagem` se não responde. Não toca o robô, a fila nem a plataforma: é a rota do healthcheck do compose. |

Para disparar uma execução e acompanhá-la:

```sh
curl -X POST http://127.0.0.1:8000/execucoes
# {"IDExecucao":4,"Status":"EM_ANDAMENTO"}
curl http://127.0.0.1:8000/execucoes/4
curl http://127.0.0.1:8000/metricas
```

Se já houver uma execução em andamento, o `POST` é recusado com 409, e a
resposta diz qual está rodando, para acompanhá-la no `GET /execucoes/{IDExecucao}`
e disparar de novo quando ela terminar. É o que acontece logo depois de subir a
API, com pacientes na fila, porque a primeira execução agendada já começou:

```sh
curl -X POST http://127.0.0.1:8000/execucoes
# {"Mensagem":"Execução recusada: já há uma execução em andamento","IDExecucaoEmAndamento":4}
```

O `IDExecucaoEmAndamento` vem `null` só se a execução terminou entre a recusa e
a consulta de qual estava rodando; aí, é só disparar de novo.

Um exemplo de `/metricas`, depois de uma execução manual que agendou 9 dos 10
pacientes, de uma agendada que agendou o que faltava e de outra agendada que
achou a fila vazia:

```json
{
  "TotalExecucoes": 3,
  "ExecucoesPorStatus": {"EM_ANDAMENTO": 0, "SUCESSO": 2, "SUCESSO_PARCIAL": 1, "FALHA": 0},
  "ExecucoesPorOrigem": {"MANUAL": 1, "AGENDADA": 2},
  "TotalItensSucesso": 10,
  "TotalItensFalha": 1,
  "TotalItensIgnorados": 0,
  "TaxaSucesso": 90.9,
  "DuracaoMediaSegundos": 36.0,
  "UltimaExecucao": {
    "IDExecucao": 3,
    "Origem": "AGENDADA",
    "Status": "SUCESSO",
    "IniciadoEm": "2026-12-14T15:00:00.104000Z",
    "FinalizadoEm": "2026-12-14T15:00:00.404000Z",
    "DuracaoSegundos": 0.3,
    "TotalItens": 0,
    "TotalSucesso": 0,
    "TotalFalha": 0,
    "MensagemErro": null
  },
  "ProximaExecucao": "2026-12-14T15:30:00.104000Z"
}
```

| Campo de `/metricas` | O que é |
| --- | --- |
| `TotalExecucoes` | Quantas execuções há no banco, de qualquer origem e status. |
| `ExecucoesPorStatus` | Quantas execuções há em cada status. Os quatro status vêm sempre, com 0 quando não há nenhuma; `EM_ANDAMENTO` é 0 ou 1. |
| `ExecucoesPorOrigem` | Quantas há de cada origem, `MANUAL` e `AGENDADA`, as duas sempre presentes. É onde se vê o agendador trabalhando: logo depois de subir, já há uma `AGENDADA`. |
| `TotalItensSucesso`, `TotalItensFalha` | Os pacientes agendados e os que falharam, somando todas as execuções. |
| `TotalItensIgnorados` | Os pacientes cuja consulta já estava na tela e que só saíram da fila (ver [Premissas](#premissas)). |
| `TaxaSucesso` | `sucesso / (sucesso + falha) × 100`, com uma casa decimal; `null` se nenhum paciente foi tentado. |
| `DuracaoMediaSegundos` | A média das execuções com duração conhecida. |
| `UltimaExecucao` | A execução mais recente, como no `GET /execucoes`. |
| `ProximaExecucao` | Quando o agendador roda o robô de novo, em UTC. |

### Execução agendada

O APScheduler sobe e para junto com a API. Ele roda o robô assim que a API
sobe e depois a cada 30 minutos, com Origem `AGENDADA`; o intervalo vem da
`INTERVALO_MINUTOS`. Se já houver uma execução em andamento, a agendada é
ignorada, com o evento `ExecucaoAgendadaIgnorada` no log, que traz o
`IDExecucaoEmAndamento`, e a próxima vem no horário de sempre. Ao parar a API,
o agendador espera a execução que estiver rodando terminar e registrar o fim.

### Linha de comando

Para o desenvolvimento, o `uv run python -m app <comando>` reúne o que ajuda a
testar o robô sem a API. Sem comando, mostra a ajuda; `-h` depois de um
comando mostra as opções dele.

| Comando | O que faz |
| --- | --- |
| `api [--porta N] [--host H]` | Sobe a API e o agendador, o mesmo que o `uvicorn` de "A API fora do Docker", até o Ctrl+C. |
| `executar [--janela]` | Uma execução de verdade: agenda os pendentes e os tira da fila. Com `--janela`, o Chrome abre com janela, para acompanhar o robô. |
| `fila [--todos]` | Os pacientes pendentes na fila; com `--todos`, também os que já saíram. |
| `resetar [--manter-agendamentos]` | Devolve os pacientes à fila, para testar de novo. A plataforma apaga junto as consultas agendadas do protocolo; com `--manter-agendamentos`, elas ficam, e a próxima execução marca os pacientes como `IGNORADO`. Pede confirmação (`-s` não pede). |
| `execucoes [ID] [-n N]` | As últimas execuções do banco. Com um `IDExecucao`, os pacientes dela, com a mensagem e o print de cada falha. |
| `destravar` | Encerra com `FALHA` a execução que ficou `EM_ANDAMENTO` porque o processo parou sem registrar o fim. Pede confirmação (`-s` não pede). |

Um teste do zero: `resetar`, `fila` (10 pendentes), `executar`, `execucoes` e
`fila` de novo (vazia). Como o `resetar` apaga as consultas, depois dele é
preciso rodar o robô até o fim, para a fila ficar vazia e as consultas
agendadas.

## Como o robô funciona

```mermaid
flowchart TD
    post["POST /execucoes<br>(api.py)"] --> registra
    job["job de 30 minutos<br>(agendador.py)"] --> registra
    registra["registra a execução EM_ANDAMENTO<br>(o banco recusa uma segunda)"] --> fila
    fila["lê os pendentes<br>(fila.py)"] --> paciente
    paciente["cada paciente, na ordem da fila<br>(execucao.py e robo.py)"] --> grava
    grava["grava o paciente assim que ele termina"] --> paciente
    grava --> fim["fecha a execução: duração, totais e status"]
```

### O caminho de cada paciente

1. **Abre a tela de agendamento do zero.** Se a sessão caiu, entra de novo pela
   página inicial: "Agendar Consulta" e o protocolo.
2. **Procura a consulta na tabela "Consultas agendadas".** Se ela já está lá, o
   paciente só sai da fila, com status `IGNORADO`. É o caso de uma execução
   que caiu entre confirmar e tirar o paciente da fila; sem essa conferência,
   a próxima agendaria de novo. Se quem agendou foi uma tentativa anterior
   desta mesma execução, o status é `SUCESSO`.
3. **Preenche o formulário com os dados exatos da fila.** A data e a hora são
   digitadas e conferidas no campo (ver [o idioma do
   navegador](#decisões-técnicas)). O médico é escolhido pela opção do CRM
   dele, e o tipo de consulta pelo texto exato. O filtro do tipo casa com
   pedaços do texto: "Consulta" traz também "Primeira Consulta" e
   "Teleconsulta".
4. **Abre o popup e confere o resumo contra a fila,** campo a campo. Se algo
   diverge, cancela sem gravar e registra a diferença.
5. **Confirma e espera a página nova** que o servidor devolve. Se ela traz o
   alerta de erro, a plataforma recusou.
6. **Só aceita o sucesso com a consulta na tabela.** O aviso de sucesso some
   em segundos; a tabela é a prova que fica.
7. **Só então tira o paciente da fila,** com o `PUT .../remover/{ordem}`. Um
   409, de quem já tinha saído, vai para o log e não é falha.
8. **Grava o paciente no banco,** antes de passar ao próximo. Se a execução
   cair depois, ele já está registrado.

A falha num paciente não interrompe os outros: ela é registrada, com a
mensagem, o print e o HTML da página, e o robô segue para o próximo.

### Falhas e novas tentativas

O robô separa as falhas em dois tipos, e é isso que decide uma nova tentativa:

- **Passageira:** lentidão (um elemento que não aparece em `ESPERA_SEGUNDOS`),
  rede, a API da fila fora do ar (5xx) na hora de tirar o paciente da fila, ou
  a tela mudando no meio de uma ação:
  outro elemento cobriu o clique, ou a página desenhou o elemento de novo.
  Também a página que volta do "Confirmar" sem recusa e sem a consulta na
  tabela, como um erro do servidor: a consulta pode ter sido gravada, e a nova
  tentativa a acha na tabela. O paciente ganha uma nova tentativa, até
  `TENTATIVAS` vezes, recomeçando da tela. Cada tentativa confere a tabela antes
  de agendar, então nunca agenda duas vezes.
- **Definitiva:** a plataforma recusou (uma validação embaixo de um campo, o
  alerta de erro depois de confirmar, um médico ou tipo que não está na lista),
  o popup divergiu da fila, ou a API da fila recusou o pedido (404 ou 422).
  Tentar de novo daria no mesmo, então o paciente falha na hora.

Qualquer outra exceção é um defeito do robô: o paciente falha sem nova
tentativa, e o log leva o traceback. Em todos os casos, a `MensagemErro`
guarda a primeira linha do erro, e o print da tela e o HTML da página vão
para `PASTA_EVIDENCIAS`, com o caminho do print em `EvidenciaCaminho`.

A leitura da fila, que abre a execução, não ganha nova tentativa. Se a API da
fila não responde, ainda não há paciente para tentar de novo: a execução
termina em `FALHA`, com o motivo na `MensagemErro`, e os pacientes continuam
na fila. A nova tentativa é a próxima execução, que o agendador roda em
`INTERVALO_MINUTOS`. Repetir na hora, sem esperar, quase sempre daria no
mesmo, e esperar dentro da execução seria o `sleep` que o robô evita.

O carregamento de uma página não segue a `ESPERA_SEGUNDOS`: vale o limite
padrão do WebDriver, de 5 minutos. O BotCity não tem uma opção para ele; o
`bot.driver.set_page_load_timeout` do Selenium o mudaria, e isso ficou para
depois (ver [Com mais tempo](#com-mais-tempo)). Um site fora do ar falha
na hora, com erro de rede, mas um servidor que aceita a conexão e não termina de
responder prende o robô até esse limite. Isso não duplica nenhuma consulta,
porque cada tentativa confere a tabela antes de agendar: só atrasa a execução, e
o agendador não começa outra enquanto ela não termina.

O banco também pode derrubar a conexão no meio de uma execução, quando o
PostgreSQL reinicia. Antes de cada uso, o SQLAlchemy confere a conexão parada
no pool e troca a que caiu (`pool_pre_ping`), e a gravação do próximo paciente
não falha. Se o banco continuar fora do ar, a execução não consegue registrar o
fim e fica `EM_ANDAMENTO` até a API subir de novo, que a encerra, ou até o
`python -m app destravar`.

### O status da execução

- **`SUCESSO`:** nenhum paciente falhou. Vale para a fila vazia e para os
  `IGNORADO`.
- **`SUCESSO_PARCIAL`:** alguns pacientes falharam, outros não.
- **`FALHA`:** todos os pacientes falharam, ou a execução não chegou ao fim (a
  fila não respondeu, o navegador não abriu, o processo parou). Nesse caso, o
  motivo fica na `MensagemErro` da execução.

## Arquitetura

Cada parte tem o seu módulo, em `app/`:

| Módulo | O que faz |
| --- | --- |
| `config.py` | A configuração, lida do ambiente e do `.env`. |
| `banco.py` | O modelo de dados do enunciado e a conexão com o banco. |
| `migracoes/` | As migrations do Alembic, que o `banco.py` aplica ao subir. |
| `fila.py` | O cliente da API da fila: os pendentes e a remoção, com os erros 404, 409, 422 e 5xx tratados um a um. |
| `navegador.py` | Abre o Chrome pelo BotCity, com o idioma e o driver. |
| `robo.py` | Os passos na tela de agendamento e o que ela deve mostrar. |
| `execucao.py` | Inicia uma execução, percorre a fila, decide o status de cada paciente e registra tudo no banco. |
| `plataforma.py` | Monta a fila e o robô de verdade em volta da execução. |
| `api.py` | A API, com os contratos em PascalCase. |
| `agendador.py` | O job do APScheduler. |
| `servidor.py` | Junta as peças de verdade: o uvicorn sobe a API por aqui. |
| `comandos.py` | A linha de comando. |
| `logs.py` | Os logs como eventos, no console e em JSON. |
| `erros.py` | As falhas passageiras e definitivas. |

**A execução não conhece a tela.** O `execucao.py` recebe a fila e o robô
prontos, e por isso é testado com uma fila e um robô falsos, sem navegador. Do
mesmo jeito, a API e o agendador recebem pronta a função que roda o robô: quem
os liga às peças de verdade é o `servidor.py`. O
[import-linter](https://import-linter.readthedocs.io/) confere essas regras nas
checagens e no CI, pelos contratos do `pyproject.toml`: a execução, a API e o
agendador não importam a tela, o BotCity nem o Selenium, e o banco não importa
a fila, a tela nem a execução.

### Modelo de dados

As tabelas `Execucao` e `ExecucaoItem` seguem o modelo do enunciado, com os
mesmos nomes, tipos e enumerações, sem campos a mais. Os itens pertencem à
execução e somem com ela, como na composição do diagrama. O que o modelo
ganhou:

- **O índice `UmaExecucaoEmAndamento`,** único e parcial: vale só para as
  execuções `EM_ANDAMENTO`. É ele que garante uma execução por vez (ver
  [Premissas](#premissas)).
- **Datas e horas em UTC.** A API as devolve com o `Z` no fim.
- **Enumerações como texto,** e não como o tipo `ENUM` do PostgreSQL: mudar um
  `ENUM` pede um `ALTER TYPE` nas migrations, e o texto basta, porque só o
  programa grava nessas colunas.

A estrutura nasce das migrations do Alembic, em `app/migracoes/versions/`, que o
programa aplica sozinho toda vez que sobe. Num banco vazio, elas criam tudo; num
banco de uma versão anterior, só o que falta, sem perder as execuções. O Alembic
anota a versão do banco na tabela `alembic_version`, e cada migration aplicada
vira o evento `BancoMigrado` no log. As constraints têm nomes previsíveis, como
`pk_Execucao`, para uma migration futura poder apagá-las ou trocá-las.

Para mudar o modelo, com o banco da `DATABASE_URL` já na última versão:

```sh
uv run alembic revision --autogenerate -m "o que mudou"  # escreve a migration nova
uv run alembic upgrade head --sql                        # mostra o SQL, sem tocar no banco
```

A migration gerada é revisada à mão antes do commit. Ela não importa o modelo:
guarda os tipos do banco, como `sa.DateTime()`, para continuar igual quando o
modelo mudar de novo. O `tests/test_migracoes.py` falha se o modelo mudar sem a
migration dele.

## Decisões técnicas

- **BotCity.** O robô usa o BotCity (`botcity-framework-web`), a ferramenta
  citada na vaga para o dia a dia. Neste escopo, a diferença para o Selenium
  puro é pequena: o BotCity Web roda sobre o Selenium, e o próprio
  `find_element` dele é uma espera explícita do Selenium. Onde a versão do
  BotCity esconderia uma falha ou atrasaria o robô, o robô usa o Selenium
  pelo `bot.driver`. O `wait_for_stale_element` não avisa quando o tempo
  esgota, então a recarga da página depois de confirmar é esperada com o
  `WebDriverWait`. O `find_elements` espera até achar e devolve `None` quando
  não acha nada; o alerta de erro, que não existe quando o agendamento dá
  certo, é procurado pelo do Selenium, que responde na hora. Os contornos que
  ele pediu:
  - No Python 3.12 ou mais novo, o `import botcity.web` quebra: ele importa o
    `undetected-chromedriver`, que usa o `distutils`, removido da linguagem. O
    `setuptools` traz um substituto.
  - Ele não baixa o chromedriver. Sem Docker, o caminho vem do Selenium
    Manager, que vem com o Selenium; no Docker, do pacote `chromium-driver`.
  - O `find_element` devolve `None` quando o elemento não aparece. Uma função
    do robô lança no lugar um erro com o seletor.
  - O `save_screenshot` dele grava uma imagem preta quando a captura falha. O
    print usa o do Selenium, que avisa a falha.
  - O `page_source` dele devolve a página já lida pelo BeautifulSoup. O HTML
    das evidências usa o do Selenium, que devolve o texto da página.
- **O idioma do navegador.** Os campos de data e hora seguem o formato do
  idioma do navegador: em inglês, a data é `MM/DD/AAAA`, e 03/01/2027 digitado
  em `DDMMAAAA` vira 1º de março. No Linux, o Chrome ignora o `--lang` e segue
  a variável `LANGUAGE=pt_BR`, que o robô define ao abrir o Chrome, e o
  Chromium do Debian precisa do pacote `chromium-l10n` para ter o português. No
  Windows e no macOS, a variável não vale, e o Chrome segue o idioma do
  sistema. Por isso o robô digita como uma pessoa e depois lê o `value` do
  campo, que é `AAAA-MM-DD` ou `HH:MM` em qualquer idioma. Se ele não bate com
  a fila, o robô escreve o valor pelo script da página, com os eventos `input`
  e `change`, e registra o evento `CampoPeloScript` no log. O popup confere de
  qualquer jeito a data e a hora que a tela entendeu.
- **Esperas sempre explícitas.** Nenhum `sleep`: o robô espera cada elemento
  aparecer (e ficar clicável, quando vai clicar), até `ESPERA_SEGUNDOS`.
- **Seletores estáveis.** A tela tem `id` em tudo, e o robô os usa. Nos combos,
  nunca a primeira opção às cegas: o médico pelo atributo com o CRM, o tipo
  pelo texto exato.
- **API assíncrona com o robô síncrono.** O `POST /execucoes` registra a
  execução e responde 202. O robô roda numa tarefa em segundo plano do
  FastAPI, que vai para uma thread porque o robô é síncrono, e a API continua
  atendendo enquanto isso.
- **APScheduler 3.** O `BackgroundScheduler` tem a sua própria thread e roda o
  robô numa thread do seu pool, sem travar a API. Ele sobe e para no ciclo de
  vida do FastAPI. A série 4 do APScheduler ainda não é estável e muda toda a
  API, então a dependência fica em `>=3.11,<4`.
- **Uma execução por vez, no banco.** Uma trava em memória não serviria a dois
  processos, como a API e a linha de comando, e uma consulta antes de inserir
  deixaria passar dois pedidos no mesmo instante. O índice único parcial faz o
  próprio banco recusar a segunda execução.
- **Migrations aplicadas ao subir.** O programa roda o `upgrade head` do Alembic
  ao abrir o banco, antes de a API atender ou de o robô rodar, e o
  `docker compose up` basta, sem um passo a mais. Com uma API só, duas subidas
  nunca migram o banco ao mesmo tempo; com várias réplicas, a migration viraria
  um passo do deploy, antes de subir a API.
- **Logs como eventos.** Cada linha tem um nome de evento e campos em
  PascalCase, com o `IDExecucao` e a `Ordem` do paciente, para responder "o que
  aconteceu com o paciente 3 da execução 7?". Nenhuma linha leva a URL da fila,
  que contém o protocolo.

As bibliotecas, além da stack pedida:

| Biblioteca | Para quê |
| --- | --- |
| `httpx` | O cliente da API da fila, com tempo máximo de resposta. |
| `pydantic-settings` | A configuração pelo ambiente e pelo `.env`, validada ao subir. |
| `SQLAlchemy` 2 | O modelo de dados e o acesso ao banco. |
| `alembic` | As migrations do banco. |
| `psycopg` | O driver do PostgreSQL. |
| `uvicorn` | O servidor da API. |
| `setuptools` | O substituto do `distutils` que o BotCity ainda importa. |
| `pytest`, `ruff`, `import-linter` | Só no desenvolvimento: os testes, o estilo e as regras de arquitetura. |
| `httpx2` | Só nos testes: o cliente que o `TestClient` do FastAPI pede no lugar do `httpx`; sem ele, os testes mostram um aviso de depreciação. |
| `testcontainers` | Só nos testes: sobe o PostgreSQL dos testes num container descartável. |

### Docker

- **Imagem:** `python:3.14-slim` com o Chromium, o chromedriver e o português
  do Debian, na mesma versão. O `.dockerignore` deixa entrar só o código e as
  dependências: o `.env`, com o protocolo, nunca vai para a imagem.
- **PostgreSQL 19,** que a API espera ficar pronto antes de subir. Usuário e
  senha são só deste banco, que só atende nesta máquina, em `127.0.0.1:5433`:
  é por ali que a API e a linha de comando fora do Docker usam o mesmo banco.
- **Parada em ordem:** o `tini` repassa o sinal de parada à API e recolhe os
  processos que o Chromium deixa. A API espera a execução em andamento, e o
  compose dá a ela até 2 minutos.
- **Healthcheck:** o compose chama o `GET /saude` a cada 30 s, e a cada 2 s
  enquanto a API sobe. A imagem não tem `curl`, então quem chama é o Python
  dela. O estado serve ao `docker compose ps` e ao `--wait`: o compose não
  reinicia a API `unhealthy`, porque o `restart` só age quando o processo para.
  Cada chamada deixa uma linha de acesso do uvicorn no log do container.
- **A imagem tem cerca de 2 GB.** O Chromium é a maior parte, e o BotCity traz
  bibliotecas de imagem (OpenCV, NumPy) que este robô não usa.

## Logs e evidências

Cada linha de log é um evento, com o `IDExecucao` e a `Ordem` do paciente. No
console, ela é legível:

```text
2026-12-11 19:30:52,068 WARNING [execução 7 · ordem 3] a tentativa 1 de 3 falhou, tentando de novo: ...
```

Cada execução grava também os seus eventos em `logs/execucao-<IDExecucao>.jsonl`,
uma linha de JSON por evento:

```json
{"Hora": "2026-12-11T22:30:52.068+00:00", "Nivel": "WARNING", "Modulo": "app.execucao", "IDExecucao": 7, "Ordem": 3, "Evento": "TentativaFalhou", "Mensagem": "...", "Tentativa": 1, "MensagemErro": "..."}
```

Os eventos: `ExecucaoRegistrada` (só no console), `FilaLida`, `PacienteIniciado`,
`CampoPeloScript`, `TentativaFalhou`, `AgendadoNaTentativaAnterior`,
`JaSaiuDaFila`, `PrintNaoSalvo`, `HtmlNaoSalvo`, `PacienteConcluido`,
`NavegadorNaoFechou`, `ErroInesperado`, `ExecucaoFinalizada`,
`ExecucaoAgendadaIgnorada`, `ArquivoDeLogNaoAbriu` e `BancoMigrado` (os três
últimos só no console). Todo paciente termina num único `PacienteConcluido`,
com o `Status`, as `Tentativas` e a `DuracaoSegundos`; a falha vem com a
`MensagemErro`, o print e, se for um erro inesperado, o `Traceback`.

Se a pasta ou o arquivo de log não abrir (sem permissão, disco cheio), o
`ArquivoDeLogNaoAbriu` avisa e a execução segue com os logs só no console: o
arquivo nunca impede que ela termine registrada no banco.

O JSON está pronto para uma ferramenta de monitoramento. Sem uma, o `jq` já
responde perguntas como "quais pacientes falharam?":

```sh
jq 'select(.Evento == "PacienteConcluido" and .Status == "FALHA")' logs/execucao-7.jsonl
```

Cada paciente que falha deixa duas evidências em `PASTA_EVIDENCIAS`
(`evidencias/`, ou `/dados/evidencias` no Docker), com o mesmo nome: o print
da tela, `<data-hora>-ordem-<N>.png`, e o HTML da página,
`<data-hora>-ordem-<N>.html`. O caminho do print fica no `EvidenciaCaminho`
do paciente, no banco e no `GET /execucoes/{IDExecucao}`; o HTML fica ao lado
dele. Um completa o outro: o print mostra a tela e o que o robô digitou, que
não entra no HTML; o HTML mostra os `id`, os elementos escondidos e o texto
inteiro dos alertas, o que ajuda a corrigir um seletor quando a tela muda. Se
um dos dois não sair, o outro sai do mesmo jeito. A tela de agendamento mostra
o protocolo, então as evidências ficam fora do Git.

## Testes e checagens

Há dois tipos de teste, e nenhum chama a plataforma real.

- **Com dublês, sem navegador nem rede.** A fila e o robô são trocados por
  versões falsas. Cobrem o caminho de cada paciente (sucesso, `IGNORADO`, falhas
  passageiras e definitivas, novas tentativas), o cliente da fila com cada tipo
  de resposta da API, o banco, a trava de uma execução por vez e a conexão que o
  banco derruba, as migrations (o banco migrado igual ao modelo), a API, o
  agendador, a subida do servidor, os logs e a linha de comando.
- **O robô no Chrome, contra uma réplica local da plataforma**
  (`tests/test_robo_na_replica.py`, com a marca `navegador`). A réplica, em
  `tests/replica/`, é um servidor em memória com só o que o robô usa: a página
  inicial com o modal do protocolo, a tela de agendamento e as duas rotas da
  fila que a execução chama. Os testes provam os seletores, as esperas, os
  combos, o popup, a recarga da página e a leitura da tabela, e rodam a
  execução inteira, da fila ao banco. E provocam as falhas que a plataforma real
  não deixa provocar: protocolo recusado, hora fora do expediente, médico ou
  tipo fora da lista, médico ocupado no horário, popup diferente da fila, sessão
  que cai, tela lenta, site fora do ar, tela que responde 503, servidor que
  grava a consulta e responde com erro e o Chrome em inglês, que entende a
  data e a hora digitadas de outro jeito.

A réplica segue o que a plataforma mostra (ids, mensagens e regras), mas prova
o robô contra o que se sabe da página: se a plataforma mudar, só uma execução
de verdade percebe.

**O banco dos testes é um PostgreSQL de verdade,** na mesma imagem do compose, e
não uma imitação: a trava de uma execução por vez, a sequência do `IDExecucao`,
as datas e a reconexão se comportam como no banco que roda a API. O
`tests/conftest.py` sobe o container com o
[testcontainers](https://testcontainers-python.readthedocs.io/) na primeira vez
que um teste pede o banco, aplica as migrations uma vez e o apaga no fim, mesmo
que o pytest seja interrompido. Por isso os testes precisam do Docker.

- **Cada teste começa com as tabelas vazias:** antes dele, um `TRUNCATE` as
  esvazia e faz o `IDExecucao` recomeçar do 1. É bem mais rápido que criar um
  banco a cada teste.
- **Sem desfazer o teste com um rollback,** que seria ainda mais rápido: o
  código testado abre as próprias sessões e grava, a API e o agendador rodam
  em outras threads, e a trava de uma execução por vez só aparece entre duas
  conexões. O rollback esconderia justamente o que se quer testar.
- **Os testes das migrations,** que precisam de um banco sem nenhuma tabela,
  ganham um banco à parte no mesmo servidor, apagado no fim.

```sh
uv run ruff check .              # estilo e erros comuns
uv run ruff format --check .     # formatação
uv run lint-imports              # regras de arquitetura
uv run pytest                    # todos os testes; os do navegador levam cerca de 1 minuto
uv run pytest -m "not navegador" # só os com dublês, em cerca de 10 s
```

Os testes do navegador usam o Chrome instalado. Para ver o robô na réplica,
com a janela aberta: `HEADLESS=false uv run pytest -m navegador`.

O CI, no GitHub Actions, roda as mesmas checagens a cada push. Os testes sobem o
PostgreSQL no Docker do runner, como numa máquina de desenvolvimento, e os do
navegador rodam num passo à parte, no Chrome do runner. Num job à parte, sobe o
`docker compose` e confere o `/saude`: a imagem se constrói, e a API sobe ao
lado do PostgreSQL e aplica as migrations nele. Lá, a URL da plataforma é uma
porta fechada e o protocolo é falso, então a execução que o agendador roda ao
subir termina em `FALHA`, sem conseguir ler a fila.

## Premissas

O enunciado deixa alguns pontos em aberto. As escolhas feitas:

- **Fila vazia:** a execução termina com `SUCESSO` e `TotalItens` 0, sem abrir o
  navegador.
- **`IGNORADO`:** o paciente cuja consulta já estava na tabela, de uma execução
  que caiu antes de tirá-lo da fila; o robô só o tira da fila. Ele entra em
  `TotalItens`, mas não em `TotalSucesso` nem em `TotalFalha`. O modelo não tem
  um campo de observação, então o motivo vai na `MensagemErro` dele: "a
  consulta já estava agendada".
- **Linha de comando:** a execução pedida pelo `python -m app executar` é
  registrada com a origem `MANUAL`, como a pedida pela API.
- **Uma execução por vez:** quem garante é o banco, com um índice único que só
  vale para as execuções `EM_ANDAMENTO`. Uma segunda execução é recusada, mesmo
  que as duas sejam pedidas no mesmo instante: pela API, com 409; pelo job,
  ignorada, com o evento `ExecucaoAgendadaIgnorada` no log; pela linha de
  comando, com uma mensagem. Os três dizem qual execução está rodando: a API
  e o job no `IDExecucaoEmAndamento`, a linha de comando no texto. A recusada
  não vira registro em `Execucao`: o enunciado não tem um status para ela, e
  registrá-la como `FALHA` distorceria as métricas. Mas a recusada gasta um
  número da sequência do PostgreSQL, e o `IDExecucao` pula um.
- **Taxa de sucesso:** é o percentual de sucesso entre os pacientes que o robô
  tentou agendar, somando todas as execuções. Os `IGNORADO` ficam fora da
  conta, porque já estavam agendados e não são acerto nem erro do robô; o
  `/metricas` os mostra à parte. Sem nenhum paciente tentado, a taxa vem vazia
  (`null`), e não 0.
- **Duração média:** é a média das execuções com duração conhecida. As que
  ainda estão em andamento e as interrompidas ficam fora.
- **Primeira execução agendada:** vem assim que a API sobe, e as seguintes a
  cada intervalo. Depois de uma queda, os pacientes que ficaram na fila são
  agendados logo, e não até 30 minutos depois. Rodar de novo é seguro: o robô
  confere a tabela antes de agendar, e só há uma execução por vez. Com a fila
  vazia, a execução termina em menos de um segundo, sem abrir o navegador. Com
  pacientes na fila, um `POST /execucoes` logo depois de subir recebe 409, com
  o ID dela, até ela terminar. Uma execução agendada que atrasa (a API
  demorando a subir, a máquina que dormiu) roda mesmo assim, em vez de ser
  pulada.
- **Execução presa:** se o processo para sem conseguir registrar o fim (um
  `docker stop` que passa do prazo, um `kill -9`, uma queda de energia), a
  execução fica `EM_ANDAMENTO` e recusa as próximas. Ao subir, a API a encerra
  com `FALHA` e a mensagem "interrompida: a API parou antes do fim", contando
  os pacientes já registrados, antes de ligar o agendador, para que a primeira
  execução agendada não seja recusada. Ela pode fazer isso sem perguntar: nesse
  momento nenhum robô dela está rodando, e só existe uma execução por vez.
- **Duração da execução presa:** fica vazia. Não se sabe quando o processo
  parou, e o tempo até o encerramento, que pode ser de dias, distorceria a
  duração média.
- **Quem roda o robô é a API.** A linha de comando é para o desenvolvimento.
  Ela usa o mesmo banco que a API, dentro ou fora do Docker, e a trava de uma
  execução por vez vale entre as duas: o `executar` é recusado enquanto a API
  roda uma execução, e a API recusa a dela enquanto o `executar` roda. Só não
  se deve subir a API no meio de um `executar`: ao subir, ela encerra como presa
  a execução em andamento, sem saber que há um robô rodando, e os dois robôs
  ficariam juntos na mesma fila. Não duplicariam consultas, porque cada um
  confere a tabela antes de agendar e a plataforma recusa o mesmo médico no
  mesmo horário, mas um deles poderia registrar falhas que não são do robô. Na
  linha de comando, o
  `python -m app destravar` encerra a execução presa à mão. Ele pergunta antes,
  porque só quem opera sabe se ainda há um robô rodando, e não mexe na execução
  se ela terminar enquanto a pergunta está na tela.
- **Container como root:** assim, o BotCity já abre o Chromium com
  `--no-sandbox`, que é como o Chrome costuma rodar em container. O container
  tem um processo só e abre só a plataforma.

## Com mais tempo

- **Autenticação na API,** para ela poder sair desta máquina.
- **Um limite para o carregamento das páginas,** perto da `ESPERA_SEGUNDOS`, no
  lugar dos 5 minutos do WebDriver, com o `bot.driver.set_page_load_timeout`
  (ver [Falhas e novas tentativas](#falhas-e-novas-tentativas)). O cuidado é o
  clique no "Confirmar": o ChromeDriver também espera a página que ele abre, e o
  limite estourado ali teria de virar falha passageira, como já acontece ao
  abrir uma URL.
- **Reabrir o Chrome que cai no meio da execução.** Hoje, os pacientes que
  faltam falham na hora, numa tentativa só, porque o erro do Selenium não é uma
  falha prevista. Eles continuam na fila, e a próxima execução, que abre um
  Chrome novo, os agenda, conferindo a tabela antes.
- **Retenção dos registros.** Cada execução, mesmo com a fila vazia, deixa uma
  linha no banco e um arquivo de log, 48 por dia no intervalo padrão, e nada é
  apagado sozinho. Os logs, as evidências e o banco guardam também o nome dos
  pacientes, fictícios aqui; com dados de verdade, viriam um prazo de guarda e o
  acesso restrito, como pede a LGPD.
- **Um teste de ponta a ponta** contra a plataforma, separado e desligado por
  padrão, porque mexe na fila e nas consultas do protocolo.
- **Alertas** quando uma execução termina com falha, por e-mail ou num canal
  da equipe, em vez de depender de alguém olhar as métricas.
- **Um orquestrador,** como o BotCity Maestro: a execução viraria uma tarefa
  dele, a fila um Datapool, e os logs e os prints iriam para lá.
