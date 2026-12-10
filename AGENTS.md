# AGENTS.md

Robô (RPA) que agenda consultas na plataforma da Clínica Hexa Saúde, com uma
API de orquestração em FastAPI, execução automática a cada 30 minutos
(APScheduler) e registro das execuções em banco. É o teste técnico de uma vaga
de Desenvolvedor RPA, com entrega até 2026-12-14.

## Estado

Só a estrutura do projeto e a configuração. O robô, a API, o agendador e o
banco ainda não existem.

## Como trabalhar

- Trabalhe em passos pequenos, explique cada decisão e prefira o código simples
  e legível a uma solução esperta.
- Siga o enunciado à risca: rotas, enums, modelo de dados e contratos em
  PascalCase. O que for ambíguo vira premissa registrada no README.
- Primeiro um robô funcional e confiável; depois os diferenciais.
- O robô preenche a tela, como uma pessoa. Nunca grave agendamentos chamando
  `POST /agendamento` direto.
- Esperas sempre explícitas: o `find_element` do BotCity com `waiting_time`, ou
  o `WebDriverWait` do Selenium pelo `bot.driver`. Nunca `bot.wait` nem `sleep`.
- Protocolo, URLs e banco só por variáveis de ambiente (`.env`, fora do Git).
  O protocolo nunca vai para código, teste, exemplo ou commit.
- `PUT .../resetar` apaga os agendamentos do protocolo, a não ser que receba
  `manter_agendamentos=true`. Pode usar no desenvolvimento, mas avise antes. A
  entrega exige a fila vazia e as consultas agendadas.
- Git: commits pequenos, no padrão Conventional Commits, em português. Commit
  e push só com pedido explícito.
