# AGENTS.md

Robô (RPA) que agenda consultas na plataforma da Clínica Hexa Saúde, com uma
API de orquestração em FastAPI, execução automática a cada 30 minutos
(APScheduler) e registro das execuções em banco. É o teste técnico de uma vaga
de Desenvolvedor RPA, com entrega até 2026-12-14.

## Estado

A API sobe com `docker compose up --build`, ao lado do PostgreSQL, ou fora do
Docker com `uv run uvicorn app.servidor:criar_app --factory`, depois de `docker
compose up -d banco`: as duas usam o PostgreSQL do compose, e a linha de comando
também. Ela dispara o robô e mostra
as execuções, as métricas e a saúde (`/saude`, que só consulta o banco e é a
rota do healthcheck do compose); o agendador sobe junto e roda o robô na hora e
depois a cada 30 minutos. Antes, a API encerra a execução que ficou presa. A
linha de comando, para o desenvolvimento, sobe a API (`uv run python -m app
api`), roda o robô (`uv run python -m app executar`), mostra a fila, a reseta,
lista as execuções e destrava uma execução presa. Quem abre o banco aplica antes
as migrations do Alembic que faltam. O README explica como rodar, as decisões
técnicas e as premissas.

## Onde está cada coisa

- `app/config.py`: a configuração, lida do ambiente e do `.env`.
- `app/banco.py`: o modelo de dados do enunciado (`Execucao`, `ExecucaoItem` e as
  enumerações) e a conexão com o banco, que aplica as migrations ao abrir.
- `app/migracoes/`: as migrations do Alembic. O `env.py` liga o Alembic ao banco,
  e cada arquivo de `versions/` é uma mudança na estrutura. A linha de comando
  do Alembic é configurada no `[tool.alembic]` do `pyproject.toml`.
- `app/erros.py`: as falhas definitivas e passageiras, que guiam as novas tentativas.
- `app/fila.py`: o cliente da API da fila (pendentes e remover; removidos e
  resetar, só para a linha de comando).
- `app/navegador.py`: abre o Chrome pelo BotCity, com o idioma e o driver.
- `app/robo.py`: os passos na tela de agendamento, o que ela deve mostrar e o
  `abrir_robo`, que abre e fecha o Chrome em volta do robô.
- `app/execucao.py`: inicia uma execução, percorre a fila, decide o status de
  cada paciente e registra tudo no banco.
- `app/plataforma.py`: monta a fila e o robô de verdade em volta da execução;
  quem roda o robô passa por aqui.
- `app/api.py`: a API, com os contratos em PascalCase; recebe o banco e o que
  roda o robô.
- `app/agendador.py`: o job do APScheduler, que roda o robô com Origem
  `AGENDADA`.
- `app/servidor.py`: monta a API e o agendador com as peças de verdade; o uvicorn a sobe por
  aqui.
- `app/comandos.py`: a linha de comando, `python -m app <comando>`: api, executar,
  fila, resetar, execucoes e destravar.
- `app/logs.py`: os logs como eventos, legíveis no console e em JSON no arquivo
  de cada execução.
- `tests/`: os testes. Quase todos usam dublês, sem navegador nem rede. Os de
  `tests/test_robo_na_replica.py` (marca `navegador`) abrem o Chrome contra a
  réplica local da plataforma, em `tests/replica/`. Todos gravam num PostgreSQL
  de verdade, que o `tests/conftest.py` sobe com o testcontainers: uma vez por
  sessão do pytest, com as tabelas vazias a cada teste.
- `Dockerfile` e `compose.yaml`: a API com o Chromium e o PostgreSQL. O
  `.dockerignore` deixa na imagem só o código e as dependências, nunca o `.env`.
- `.github/workflows/ci.yml`: o CI, que roda as mesmas checagens a cada push e,
  num job à parte, sobe o compose e confere o `/saude`.

## Checagens

Rode antes de cada commit; o CI repete as mesmas. Os testes precisam do Docker,
para o PostgreSQL.

```sh
uv run ruff check .          # estilo e erros comuns
uv run ruff format --check . # formatação (sem --check, formata)
uv run lint-imports          # regras de arquitetura, no pyproject.toml
uv run pytest                # testes; com -m "not navegador", só os sem navegador
```

As regras de imports:

- A execução (`app/execucao.py`) não importa a tela (`app/robo.py`,
  `app/navegador.py`), nem o BotCity ou o Selenium. Ela recebe o robô pronto, e
  por isso é testada com um robô falso.
- A API (`app/api.py`) e o agendador (`app/agendador.py`) também não importam
  a tela nem o `app/plataforma.py`: recebem pronto o que roda o robô e são
  testados com um robô falso.
- O banco (`app/banco.py`) é a base: não importa a fila, a tela nem a execução.

## Como trabalhar

- Trabalhe em passos pequenos, explique cada decisão e prefira o código simples
  e legível a uma solução esperta.
- Siga o enunciado à risca: rotas, enums, modelo de dados e contratos em
  PascalCase. O que for ambíguo vira premissa registrada no README.
- Primeiro um robô funcional e confiável; depois os diferenciais.
- O robô preenche a tela, como uma pessoa. Nunca grave agendamentos chamando
  `POST /agendamento` direto.
- Falhas: a tela e a fila traduzem o que recebem em `FalhaDefinitiva` (uma
  recusa, que se repetiria) ou `FalhaPassageira` (lentidão, rede ou a tela
  mudando no meio de uma ação, que ganha nova tentativa). As duas vão para o log
  numa linha; qualquer outra exceção é defeito e vai com o traceback. A
  `MensagemErro` guarda só a primeira linha do erro. Cada tentativa recomeça da
  tela e confere a tabela antes de agendar, para nunca agendar duas vezes.
- Logs: cada linha é um evento, com `extra=evento("Nome", Campo=valor)` e os
  campos em PascalCase. O `IDExecucao` e a `Ordem` entram sozinhos, pelo
  contexto; não os repita na mensagem. Nenhuma linha leva a URL da fila, que
  contém o protocolo.
- A réplica (`tests/replica/`) tem só o que o robô usa da plataforma, com os
  mesmos ids, mensagens e regras. Se o robô mudar porque a tela mudou, mude a
  réplica junto e confira na plataforma real à mão: a réplica não percebe a
  plataforma mudando. Cada falha nova que a réplica simula é um atributo da
  `Replica`, ligado pelo teste.
- Banco: toda mudança no modelo (`app/banco.py`) vem com a sua migration. Gere
  com `uv run alembic revision --autogenerate -m "o que mudou"`, com o banco da
  `DATABASE_URL` na última versão, e revise o arquivo à mão: o autogenerate não
  percebe tudo, e um nome trocado sai como uma coluna apagada e outra criada,
  com os dados perdidos. A migration não importa o `app`. Uma migration que já
  está na `main` não muda: a correção é outra migration. O
  `tests/test_migracoes.py` falha se o modelo mudar sem a migration dele.
- Esperas sempre explícitas: o `find_element` do BotCity com `waiting_time`, ou
  o `WebDriverWait` do Selenium pelo `bot.driver`. Nunca `bot.wait` nem `sleep`.
- Protocolo, URLs e banco só por variáveis de ambiente (`.env`, fora do Git).
  O protocolo nunca vai para código, teste, exemplo ou commit. A tela de
  agendamento mostra o protocolo, então os prints e o HTML em `evidencias/`
  também ficam fora do Git e nunca entram no README.
- `PUT .../resetar` (`python -m app resetar`) apaga os agendamentos do
  protocolo, a não ser que receba `manter_agendamentos=true`. Pode usar no
  desenvolvimento, mas avise antes. A entrega exige a fila vazia e as consultas
  agendadas.
- Git: commits pequenos, no padrão Conventional Commits, em português. Commit
  e push só com pedido explícito.
