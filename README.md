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

Se um paciente falha por lentidão ou rede, o robô tenta de novo, até
`TENTATIVAS` vezes. Uma recusa da plataforma não ganha nova tentativa, porque
se repetiria. Cada paciente que falha deixa um print da tela em `evidencias/`,
que fica fora do Git porque a tela mostra o protocolo.
