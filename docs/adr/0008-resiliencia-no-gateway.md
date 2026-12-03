# 0008. Concentrar timeout, retry e fallback técnico no gateway

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

O enunciado exige, para toda capacidade, timeout explícito, retry limitado com backoff para falhas transitórias e fallback técnico para um destino equivalente em outro provider, com o número máximo de tentativas por destino declarado no README (requisito 5). Cada mecanismo pode morar no gateway ou na aplicação, desde que o ADR diga onde (enunciado, requisito 5). Toda feature síncrona tem de responder com sucesso via fallback, ou com erro explícito, em até 15 s quando o provider trava (enunciado, requisito 6 e "Critérios de Aceite"), e a borda corta em 30 s sem bytes.

Medido sem nenhuma configuração de resiliência (LiteLLM v1.102.1), com o primário de uma capacidade em cada modo de falha do provider simulado:

| Modo no primário | Tentativas | Resultado |
|---|---|---|
| `error_500` | 3, todas no primário | `500` em 4–5 s, sem tentar o outro provider |
| `error_429` | 3, todas no primário | `429` em 6,5–8,8 s, sem tentar o outro provider |
| `timeout` | 1, presa | sem resposta: o timeout padrão do gateway é de 6.000 s |

Dentro do gateway há duas camadas que podem repetir (o roteador e o cliente SDK interno de cada chamada) e, na aplicação, uma terceira (o SDK `openai`). Retries em mais de uma camada se multiplicam (enunciado, requisito 5): com o SDK da aplicação no padrão, foram 9 tentativas no provider para uma única requisição (plano de refatoração, revisão 1).

## Opções consideradas

1. **Tudo no gateway:** timeout por destino, retry por tipo de erro e fallback entre capacidades equivalentes; a aplicação só tem um timeout total de segurança e não repete nada.
2. **Fallback na aplicação:** o gateway só repete; a aplicação captura o erro e chama uma segunda capacidade.

## Decisão

Opção 1. Em `gateway/config.yaml`:

- **Fallback técnico:** cada capacidade tem um segundo grupo, `<capacidade>-fallback`, com o modelo `large` equivalente do outro provider, e `router_settings.fallbacks` liga um ao outro.
- **Retry por tipo de erro** (`router_settings.retry_policy`): `500` e `429` têm 1 retry (máximo de **2 tentativas por destino**); timeout tem 0 (**1 tentativa** e direto ao fallback); os demais erros não são repetidos. O `429` respeita o `Retry-After`.
- **Uma camada só:** `max_retries: 0` em cada destino, para o cliente interno do gateway não repetir por conta própria; na aplicação, o SDK `openai` também usa `max_retries=0`.
- **Timeout por tentativa**, pelo orçamento de cada feature: 5 s para `ticket-classification` e `order-extraction` (chamada normal de ~1,1 s); 20 s para `reply-suggestion` e `topics-report` (~16 s e ~10 s por chamada, sem streaming). **Revisto em 2026-12-02:** a F2 passou a streaming (ADR 0010), e os destinos dela ganharam `stream_timeout` de 5 s (tempo sem receber trecho; o primeiro token normal leva 0,8 s).
- **Aplicação:** prazo total por chamada no SDK, como rede de segurança que não depende do gateway: 12 s em F1 e F4 (síncronas, limite de 15 s pela borda) e 25 s em F2 e F3 (abaixo dos 30 s da borda). **Revisto em 2026-12-02:** era 25 s para todas; com o gateway aceitando a conexão e sem responder, F1 e F4 levariam 25 s.

| Capacidade | Primário | Fallback técnico | Timeout | Máximo por destino (500/429 · timeout) |
|---|---|---|---|---|
| `ticket-classification` | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | 5 s | 2 · 1 |
| `reply-suggestion` | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | 20 s | 2 · 1 |
| `topics-report` | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | 20 s | 2 · 1 |
| `order-extraction` | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | 5 s | 2 · 1 |

Uma piscada (um `500` ou `429` isolado) é absorvida no mesmo provider; um travamento não é esperado duas vezes. A opção 2 colocaria de volta na aplicação o conhecimento de qual capacidade substitui qual e o tratamento de erro por tipo, e mudar a política exigiria rebuild.

## Consequências

- Medido depois, com o primário em cada modo de falha: `error_500` → 2 tentativas no primário e `200` no outro provider (~4 s); `error_429` → 2 tentativas e `200` (6,5–7,5 s); `timeout` → 1 tentativa e `200` (F1 em ~6 s; F3, com timeout de 20 s, em ~23 s).
- O fallback técnico vai para o outro modelo `large`, que dá a mesma saída: a suíte de caracterização continua passando com o primário fora do ar.
- A política é configuração: muda-se em `gateway/config.yaml` e reinicia-se só o gateway.
- F1 e F4 respondem em até ~13 s pela borda em qualquer cenário: com os dois `large` travados, a cadeia do gateway leva 10,5–12,4 s (o roteador às vezes espera ~2 s entre um destino e o próximo), e o prazo de 12 s da aplicação corta o resto. **F2 e F3 ainda não cabem nos 15 s** com o primário travado: sem streaming, a F2 levaria 20 s no primário mais ~16 s no fallback, acima do timeout total da aplicação (25 s) e dos 30 s da borda. Isso é tratado pelas decisões de modo de execução dessas features, que mudam o que "uma tentativa" significa (o primeiro trecho do streaming; uma tarefa assíncrona).
- Os grupos `<capacidade>-fallback` não precisam estar na lista de capacidades da chave da aplicação: ela só pede os nomes primários.
- A configuração do gateway é montada como pasta (`./gateway:/etc/litellm:ro`), e não como arquivo único: editores salvam criando um arquivo novo, e um bind mount de arquivo único (Docker Desktop no WSL) continuava apontando para o antigo, e o `restart` do gateway falhava.

## Evidência

```bash
scripts/ambiente.sh reset
scripts/ambiente.sh falha openai error_500 gpt-fake-large
scripts/ambiente.sh chamar F1
scripts/ambiente.sh calls          # gpt-fake-large 500, gpt-fake-large 500, claude-fake-large 200
scripts/ambiente.sh reset
scripts/ambiente.sh falha openai timeout gpt-fake-large
scripts/ambiente.sh chamar F1      # status=200 em ~6 s
scripts/ambiente.sh calls          # gpt-fake-large (preso), claude-fake-large 200
scripts/ambiente.sh reset
```
