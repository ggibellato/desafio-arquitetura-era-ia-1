# 0011. Guardar as tarefas da F3 em memória e processar os lotes em paralelo limitado

- Status: aceita
- Data: 2026-12-02
- Nível: software

## Contexto

A F3 passou a assíncrona (ADR 0010): o pedido é aceito na hora (`202`, `Location`, `Retry-After`), a URL de status mostra `pending`, `running` ou `failed` com o motivo, e redireciona (`303`) para o resultado quando a tarefa chega a `done`. Uma tarefa que não consegue terminar chega a `failed` em até 60 s e nunca fica presa em `running` (enunciado, requisito 6 e "Critérios de Aceite"). Isso exige duas peças que a aplicação não tinha: o **estado das tarefas** e um **executor** que roda os lotes fora da requisição.

Fatos que pesam:

- Sobreviver a um reinício da aplicação com tarefas em andamento está fora de escopo no enunciado; deduplicar pedidos iguais também (enunciado, "Fora de escopo").
- Cada serviço novo no compose exige um ADR que o justifique a partir de um requisito (enunciado, "Restrições").
- O mês tem 5.000 tickets: 34 lotes de 150, de ~10 s cada (~6 min em sequência). Ninguém está esperando, e o painel não expõe callback (enunciado, "O contrato do helpdesk").
- A agregação dos temas (contagens e os 3 primeiros exemplos de cada tema) depende da ordem em que os lotes são somados.

## Opções consideradas

Estado e executor:

1. **Em memória, na aplicação:** um registro de tarefas no processo e um executor em thread.
2. **No banco que já existe** (o Postgres do gateway): uma tabela de tarefas.
3. **Fila e worker novos** (ex.: Redis e um serviço worker).

Lotes:

1. **Em sequência** (~6 min para o mês).
2. **Em paralelo limitado** (4 por vez).

## Decisão

**Estado em memória, na aplicação.** Uma porta (`TaskRunner`, em `ports.py`: "aceite um trabalho, devolva um id; informe o estado") e um adaptador (`adapters/memory_tasks.py`, `InMemoryTaskRunner`) com um dicionário protegido por trava e um `ThreadPoolExecutor` de até 2 relatórios simultâneos. O ponto de composição (`main.py`) monta o adaptador; trocar por um banco ou por uma fila é trocar o adaptador. Qualquer exceção do trabalho encerra a tarefa em `failed` com o motivo; a falta de modelo (`ModelUnavailable`) tem um motivo próprio.

A opção 2 acoplaria a aplicação ao banco que é do gateway (duas responsabilidades no mesmo banco) e traria driver e migração para a aplicação, para uma durabilidade que o enunciado não pede. A opção 3 acrescentaria dois serviços, com ADR e imagens novas, ao caminho do avaliador, pelo mesmo motivo.

**Lotes em paralelo, até 4 por vez** (`report.PARALLEL_BATCHES`), **agregados na ordem original**: cada lote guarda a resposta na posição dele, e a soma é feita do primeiro ao último depois que todos terminam. O mesmo período dá sempre o mesmo relatório. A primeira falha de um lote interrompe o relatório e cancela os lotes que ainda não começaram.

## Consequências

- Medido pela borda: `POST` do mês em ~20 ms; relatório pronto em ~1,5 min (era ~6 min em sequência), com `total_tickets` 5000 e exatamente 34 chamadas `topics` no `/admin/calls`. Dois pedidos do mês deram relatórios idênticos, campo a campo.
- Com os dois providers inteiros em `error_500`, a tarefa chega a `failed` com o motivo em ~11 s. Com os providers travados, cada chamada tem o prazo de 25 s da aplicação (ADR 0008), então a falha chega em menos de 60 s.
- Até 4 chamadas simultâneas ao gateway por relatório (8 com dois relatórios ao mesmo tempo), contra o limite de 600 requisições por minuto da chave da aplicação (ADR 0004); o custo de um relatório não muda (os mesmos 34 lotes), só chega mais rápido ao orçamento mensal (ADR 0007).
- **Exige um único processo da aplicação:** com mais de um worker do uvicorn, cada processo teria o seu registro, e o status poderia cair num processo que não conhece a tarefa. O serviço `app` roda com um processo.
- Um reinício do `app` perde as tarefas em andamento e os resultados prontos (fora de escopo). Pedidos iguais criam tarefas diferentes (deduplicar está fora de escopo).
- Nenhum serviço novo no compose.

## Evidência

```bash
curl -s -i -X POST localhost:8000/reports/topics -H 'Content-Type: application/json' -d '{"start": "2026-08-01", "end": "2026-08-31"}'
curl -s -i localhost:8000/reports/topics/status/<id>        # 200 running "progress" … 303
curl -s localhost:8000/reports/topics/<id>                  # total_tickets 5000
curl -s "localhost:8090/admin/calls?last=200"               # 34 chamadas topics
```
