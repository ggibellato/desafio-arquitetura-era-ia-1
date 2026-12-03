# 0010. Escolher o modo de execução de cada feature pelo contrato dela

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

Na `v2-decoupled`, as quatro features são síncronas, como na `v1`. Uma chamada a LLM demora segundos, custa por token, chega aos poucos e prende conexões, e a pergunta certa não é "qual modo adotar", mas "qual para cada caso de uso" (enunciado, requisito 6). Cada feature é decidida pelas três perguntas da árvore de decisão: **alguém está esperando agora?**, **cabe no orçamento de latência?**, **é consumível aos poucos?** (enunciado, requisito 6).

Restrições que a decisão precisa cumprir, medidas pela borda (enunciado, requisito 6): F1 completa em até 3 s; F2 com o primeiro trecho em até 1,5 s e o texto chegando até completar; F3 aceitando o mês inteiro em até 1 s, com o relatório dos 5.000 tickets disponível depois; nenhuma requisição termina em `504` da borda (30 s sem bytes, `edge/nginx.conf`); toda feature síncrona responde, com sucesso ou com erro explícito, em até 15 s quando o provider trava.

Números medidos no provider simulado e pela borda (README, seções "Diagnóstico da v1" e "Tabela de capacidades"): uma classificação ou extração leva ~1,2 s; a sugestão leva ~16–18 s sem streaming, com o primeiro token em 0,8 s no `large`; o relatório do mês são 34 lotes de 150 tickets, de ~10 s cada, em sequência (~6 min).

## Opções consideradas

Para cada feature, as mesmas três:

1. **Síncrono:** uma requisição, uma resposta.
2. **Streaming** (Server-Sent Events): a resposta vai chegando na mesma conexão.
3. **Assíncrono** (Asynchronous Request-Reply): o pedido é aceito na hora, e o resultado é buscado depois.

Streaming muda a espera percebida, mas a conexão continua aberta; assíncrono libera a conexão, mas cobra estado e mais peças para operar (enunciado, "Dicas finais"). O que cada opção custaria em cada feature está na seção dela, abaixo.

## Decisão

| Feature | Modo | Pergunta que decidiu |
|---|---|---|
| F1 Classificar ticket | síncrono | alguém está esperando, e cabe no orçamento de latência |
| F2 Sugerir resposta | streaming (SSE) | alguém está esperando, não cabe inteiro no orçamento, e é consumível aos poucos |
| F3 Relatório de temas | assíncrono (Asynchronous Request-Reply com consulta de status) | ninguém está esperando, e não cabe no orçamento de latência |
| F4 Extrair dados do pedido | síncrono | cabe no orçamento de latência, e a saída não é consumível aos poucos |

### F1 Classificar ticket: síncrono

- **Características do contrato:** roda na abertura do ticket, com o cliente esperando a confirmação na tela; saída curta, de valores fixos (enunciado, "O contrato do helpdesk").
- **Alguém está esperando agora?** Sim, o cliente. **Cabe no orçamento de latência?** Sim: ~1,2 s pela borda, contra 3 s. **É consumível aos poucos?** Não: dois campos de valores fixos.
- **Decisão:** síncrono. Streaming não teria o que entregar aos poucos; assíncrono faria o cliente esperar mais, com polling, por uma chamada de ~1 s.
- **Cauda aceita (2026-12-02):** cerca de 1 chamada em 30 leva de ~3,5 a ~4,7 s, acima dos 3 s. Medido camada por camada: a pausa (~2,4 a ~3,6 s, mais ou menos a cada 30 s) acontece no provider simulado, depois que ele termina de gerar e fora do `duration_ms` que registra; aparece chamando o provider direto, sem gateway nem aplicação, inclusive pelo IP, e não aparece no `/health` de nenhum serviço. Descartados por medição: o gateway (recarga de configuração, registro de gasto, tipo de chave), a aplicação e o DNS. `provider-fake/` não pode ser alterado (enunciado, "Restrições"); um timeout de ~1,6 s na primeira tentativa trocaria a pausa por falsos timeouts e chamadas pagas em dobro, e ainda passaria de 3 s se os dois providers pausassem. A F1 continua em ~1,1–1,2 s na mediana.
- **Contrato:** `POST /tickets/classification` → `200` `{"ticket_id", "category", "priority"}` (o contrato atual). Falha explícita: `503` `{"detail": ...}` (ADR 0009).
- **Tempo:** com o primário travado, 1 tentativa de 5 s e fallback (ADR 0008): ~6 s. A aplicação dá no máximo 12 s ao gateway, então a resposta (sucesso ou `503`) chega em até ~13 s pela borda, mesmo que o gateway não responda.

### F2 Sugerir resposta: streaming

- **Características do contrato:** o atendente está olhando a tela e começa a ler e editar assim que o texto aparece; saída longa (enunciado, "O contrato do helpdesk").
- **Alguém está esperando agora?** Sim, o atendente. **Cabe no orçamento de latência?** Não inteiro: o texto completo leva ~16–18 s, e o primeiro trecho tem de aparecer em 1,5 s. **É consumível aos poucos?** Sim: é texto, e o atendente já começa a ler.
- **Decisão:** streaming com Server-Sent Events, consumindo o modelo também em streaming. O primeiro trecho depende do primeiro token do modelo (0,8 s no `large`), e não do texto inteiro.
- **O que esta decisão não pode ser:** passar no 1,5 s "por acidente". Por exemplo: ficar síncrona e cumprir o tempo só quando o fallback cai no `mini`, que é mais rápido; ou devolver `text/event-stream` com a aplicação recebendo o texto inteiro do modelo antes de transmitir, quando o primeiro trecho sairia aos ~16 s. A justificativa é a terceira pergunta (consumível aos poucos), não a velocidade.
- **Contrato** (enunciado, requisito 6 e Contratos sugeridos): `POST /tickets/reply-suggestion` → `200`, `Content-Type: text/event-stream`; eventos `data: {"chunk": "..."}` até `event: end` com `data: {"ticket_id": "..."}`. Erro no meio do stream (o `200` já foi enviado): `event: error` com `data: {"ticket_id": "...", "message": "..."}`, e o stream termina. Se nenhum modelo responder antes do primeiro trecho, a falha é `503` com o corpo do ADR 0009: a aplicação busca o primeiro trecho antes de responder, enquanto o status ainda não saiu. Um erro no meio do stream não aciona fallback: o atendente já leu parte do texto, e recomeçar com outro modelo o duplicaria.
- **O que exige operar:** nada no caminho pode acumular a resposta. Medido camada por camada (primeiro bloco / blocos): provider 0,26 s / 611; gateway em modo stream 0,96 s / 608; aplicação direta 0,87 s / 607; pela borda 0,83 s / 607. **Revisto em 2026-12-02:** a hipótese de que a borda acumularia a resposta (o `proxy_buffering` padrão do nginx) não se confirmou: sem o header `X-Accel-Buffering: no`, a borda também repassou trecho a trecho (0,86 s / 607), porque o nginx entrega o que recebe assim que o cliente aceita. O header fica como proteção barata caso compressão ou cache sejam ligados na borda. A conexão fica aberta durante toda a geração (~16 s), o que ocupa um worker da aplicação nesse tempo.
- **Timeout:** com streaming, o que importa é o tempo sem receber trecho, e não a geração inteira: no gateway, `stream_timeout` de 5 s nos destinos da F2 (com o primário travado, o primeiro trecho passou de 20,85 s para 5,97 s); na aplicação, o prazo de 25 s vale para cada leitura.

### F3 Relatório de temas: assíncrono

- **Características do contrato:** lê os tickets do período; o mês inteiro são 5.000 tickets; quem pede é um painel interno no navegador, que não expõe callback; ninguém fica esperando olhando para ele (enunciado, "O contrato do helpdesk").
- **Alguém está esperando agora?** Não. **Cabe no orçamento de latência?** Não: ~6 min para o mês, contra 1 s para aceitar o pedido e 30 s de paciência da borda. **É consumível aos poucos?** Não: os temas são agregados do período inteiro, e um relatório parcial engana quem lê.
- **Decisão:** assíncrono, no padrão Asynchronous Request-Reply com consulta de status. **"Não expõe callback" elimina a variante com webhook:** o servidor não tem para onde avisar que terminou, então o cliente consulta a URL de status. Streaming deixaria uma conexão aberta por ~6 min sem nada consumível para mostrar; síncrono é a dor original (`504` em 30 s e gasto continuando por ~6 min).
- **Contrato** (enunciado, requisito 6 e Contratos sugeridos): `POST /reports/topics` → `202 Accepted` com `Location: /reports/topics/status/{id}` e `Retry-After`; `GET` na URL de status → `200` com `{"state": "pending" | "running" | "failed", ...}` (com `progress` enquanto roda e o motivo quando `failed`) e, quando a tarefa chega a `done`, `303 See Other` com `Location: /reports/topics/{id}`; `GET` no resultado → `200` com o relatório (o contrato atual: `start`, `end`, `total_tickets`, `topics`). Uma tarefa que não consegue terminar chega a `failed` em até 60 s e nunca fica presa em `running`. Erros de entrada (período inválido) continuam síncronos: `422` na hora.
- **Falha sem modelo** (ADR 0009): a F3 não tem modelo fraco; sem `large`, a tarefa vai para `failed` com o motivo.
- **O que exige operar:** estado das tarefas (identificador, estado, progresso, resultado ou motivo) e um executor que processa os lotes fora da requisição. Decidido no ADR 0011: em memória, no processo da aplicação, com até 4 lotes em paralelo. Sobreviver a um reinício da aplicação com tarefas em andamento está fora de escopo no enunciado.

### F4 Extrair dados do pedido: síncrono

- **Características do contrato:** alimenta uma automação de troca e devolução, sem revisão humana; um campo errado gera uma troca errada, que custa frete, estoque e cliente (enunciado, "O contrato do helpdesk").
- **Alguém está esperando agora?** Uma automação, sem humano. **Cabe no orçamento de latência?** Sim: ~1,2 s, e a F4 não tem limite de tempo próprio além do geral (síncrona: até 15 s com o provider travado, nunca `504`). **É consumível aos poucos?** Não: um JSON curto que dispara uma ação.
- **Decisão:** síncrono. Assíncrono pagaria estado e polling por uma chamada de ~1 s, sem ganho medido; a automação já tem como reagir à falha explícita (`503`) e reprocessar depois.
- **Contrato:** `POST /tickets/extraction` → `200` `{"ticket_id", "order_number", "product"}` (o contrato atual). Falha explícita: `503` `{"detail": ...}` (ADR 0009).
- **Tempo:** como a F1: ~6 s com o primário travado e, no pior caso, `503` em até ~13 s pela borda.

## Consequências

- O contrato muda para F2 (streaming) e F3 (assíncrono), e por isso a mudança acontece depois da tag `v2-decoupled`. A suíte de caracterização continua sendo o registro do comportamento antigo nas tags; na `main`, os testes de F2 e F3 passam a seguir o contrato novo.
- **A operar:** na F2, conexões abertas durante a geração e nenhum buffer no caminho; na F3, o estado das tarefas e o executor em segundo plano. F1 e F4 não acrescentam nada.
- Os timeouts por tentativa do gateway (ADR 0008) foram calculados para respostas sem streaming. Para a F2, o que importa passa a ser o tempo até o primeiro trecho, e para a F3, o tempo de cada lote dentro da tarefa; os dois são revistos na implementação.
- A falha explícita muda de forma junto com o modo (ADR 0009): evento `error` no stream da F2, estado `failed` com motivo na F3.
- **Fora de escopo** (enunciado, "Fora de escopo"): sobreviver a reinício com tarefas em andamento, cancelar a geração no provider quando o cliente fecha o stream, Batch API, deduplicar pedidos de relatório repetidos e circuit breaker.

## Evidência

As medições que sustentam cada pergunta estão no README ("Diagnóstico da v1", "Tabela de capacidades", "Tabela de fallback") e em `python3 scripts/comparar_modelos.py`. O comportamento implementado, pela borda:

```bash
# F1 e F4 síncronas: ~1,2 s; com o primário travado, ~6 s pelo fallback (limite 15 s)
curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' -X POST localhost:8000/tickets/classification \
  -H 'Content-Type: application/json' -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou"}'
scripts/ambiente.sh falha openai timeout gpt-fake-large && scripts/ambiente.sh chamar F4 && scripts/ambiente.sh reset

# F2 em streaming: primeiro trecho em ~0,9 s, texto chegando aos poucos, event: end no fim
curl -N -X POST localhost:8000/tickets/reply-suggestion \
  -H 'Content-Type: application/json' -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou"}'

# F3 assíncrona: 202 em ~20 ms, status com progresso, 303 e o relatório com total_tickets 5000
curl -s -i -X POST localhost:8000/reports/topics -H 'Content-Type: application/json' \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
curl -s -i localhost:8000/reports/topics/status/<id>
curl -s localhost:8000/reports/topics/<id>

# Os contratos de cada modo também são conferidos pelos testes da main
pytest tests/main -q
```
