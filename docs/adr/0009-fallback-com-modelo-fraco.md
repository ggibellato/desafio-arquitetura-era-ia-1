# 0009. Decidir o fallback com modelo fraco feature por feature

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

Com o fallback técnico (ADR 0008), cada capacidade sobrevive à queda de um provider. Quando os dois modelos `large` estão fora, sobra uma escolha que o enunciado trata como decisão de produto, e não de infraestrutura: responder com um modelo `mini` ou falhar explicitamente (enunciado, requisito 5). A pergunta é "uma resposta pior é melhor que nenhuma resposta, para quem consome esta feature?" (enunciado, "Dicas finais").

Antes desta decisão, sem nenhum `large`, as quatro features respondiam `500 Internal Server Error` em texto puro: a exceção do SDK vazava da aplicação, sem status nem motivo que o cliente pudesse tratar.

**Evidência** (provider simulado, saída determinística; reproduzível com `python3 scripts/comparar_modelos.py`): `gpt-fake-large` × `gpt-fake-mini` nas mesmas entradas. Os dois `large` dão a mesma saída entre si, e os dois `mini` também, então a comparação vale para os dois providers.

| Tarefa | Amostra | `mini` × `large` | Tempo `large` → `mini` |
|---|---|---|---|
| `classify` | 40 tickets aleatórios | iguais em 40/40 | ~1,15 s → ~0,43 s |
| `extract` | os mesmos 40 | **diferentes em 16/40** | ~1,20 s → ~0,38 s |
| `suggest` | 3 tickets | mesmo conteúdo, texto com ~44% do tamanho (≈1.070 × ≈2.420 caracteres) | ~16–18 s → ~2,1 s |
| `topics` | 3 lotes reais de 150 tickets (3, 12 e 21 de agosto) | iguais em 3/3 | ~10,5 s → ~2,7 s |

As 16 diferenças da extração são de dois tipos:

- **4 números de pedido errados**, sempre quando o ticket cita uma nota fiscal antes do pedido: o `mini` devolve o número da nota (ex.: `TK-01143`, nota 948910 e pedido 115550 → `#948910` no lugar de `#115550`). O número errado tem formato válido (`#` + 6 dígitos) e passa na validação da aplicação: é um erro silencioso.
- **12 produtos omitidos**: o `mini` devolve `product: null` onde o `large` acha o produto (ex.: `TK-01753`, "bota de couro").

## Opções consideradas

Para cada feature: (A) cair para o `mini` depois do fallback técnico; (B) falhar explicitamente.

## Decisão

Formato da falha explícita: **`503 Service Unavailable`** com `{"detail": "Nenhum modelo de IA disponível para atender o pedido agora. Tente novamente em instantes."}`. É indisponibilidade temporária, e o corpo segue o formato `{"detail": …}` que a aplicação já usa nos outros erros (`422`, `502`).

Implementação: o modelo fraco é o último destino da cadeia de fallback do gateway (`<capacidade>-weak`, com as mesmas regras de retry e timeout: no máximo 2 tentativas). Na aplicação, o adaptador do gateway traduz qualquer erro do gateway na exceção `ModelUnavailable`, que faz parte do contrato da porta (`ports.py`), e o ponto de composição (`main.py`) a transforma no `503`. Se até o modelo fraco falhar, F1 e F2 também respondem `503`.

### F1 Classificar ticket: cai para o `mini`

- **Quem consome:** o cliente, esperando a confirmação na tela, na abertura do ticket (enunciado, "O contrato do helpdesk").
- **O que o `mini` muda:** nada na amostra (40/40 iguais), e ainda responde mais rápido.
- **Custo de errar × de não responder:** uma classificação fora do esperado ainda passa pela triagem humana depois; ficar sem confirmação justamente na instabilidade dos providers é a falha mais visível para o cliente.
- **Destino fraco:** `openai/gpt-fake-mini`.

### F2 Sugerir resposta: cai para o `mini`

- **Quem consome:** o atendente, que lê e edita o texto assim que ele aparece (enunciado, "O contrato do helpdesk").
- **O que o `mini` muda:** o mesmo conteúdo, com menos texto. O erro é de estilo, não de fato.
- **Custo de errar × de não responder:** há um humano revisando; uma sugestão mais curta que ele edita é melhor que a tela vazia no momento em que a fila cresce.
- **Destino fraco:** `anthropic/claude-fake-mini`.

### F3 Relatório de temas: falha explícita

- **Quem consome:** um painel interno; ninguém fica esperando (enunciado, "O contrato do helpdesk").
- **O que o `mini` muda:** nada nos 3 lotes comparados.
- **Custo de errar × de não responder:** como ninguém está esperando, atrasar o relatório custa pouco; já um relatório de gestão que mistura lotes processados por modelos diferentes, sem avisar o leitor, custa confiança no número. A amostra de 3 lotes é pequena para garantir o mês inteiro. Falhar com motivo e pedir de novo quando um `large` voltar preserva a qualidade.
- **Sem destino fraco.**

### F4 Extrair dados do pedido: falha explícita

- **Quem consome:** uma automação de troca e devolução, sem revisão humana; um campo errado gera uma troca errada, que custa frete, estoque e cliente (enunciado, "O contrato do helpdesk").
- **O que o `mini` muda:** 4 de 40 pedidos com o número errado (o da nota fiscal), em formato válido, e 12 de 40 sem produto.
- **Custo de errar × de não responder:** em dinheiro, um número de pedido errado é uma troca enviada para o pedido de outra pessoa: frete de ida e volta, item fora do estoque e dois clientes afetados. Sem humano no meio, nada barra o erro. Parar a automação e reprocessar quando um `large` voltar é mais barato.
- **Sem destino fraco.**

## Consequências

- Medido com `gpt-fake-large` e `claude-fake-large` em `error_500`, pela borda: F1 → `200` em ~5,6 s (2 + 2 tentativas nos `large`, `gpt-fake-mini` 200); F2 → `200` em ~7,1 s (`claude-fake-mini` 200); F3 e F4 → `503` com o corpo acima, em ~5 s, sem nenhuma chamada a `mini`.
- A resposta da F1 e da F2 com o `mini` não traz nenhuma marca de que veio do modelo fraco: o contrato da feature não muda. Na F2, o atendente vê só um texto mais curto.
- `ports.py` passou a ter uma classe concreta (a exceção do contrato): A caiu de 1,00 para 0,67 e D subiu de 0,00 para 0,33, longe da zona de dor. Um módulo só para a exceção seria uma folha concreta importada por outros (D = 1), sem melhorar o desenho.
- **Conferido com a F2 em streaming (2026-12-02):** sem nenhum `large`, o stream vem inteiro do `claude-fake-mini`; sem modelo nenhum, a falha acontece antes do primeiro trecho e continua sendo `503` com o mesmo corpo; um erro no meio do stream vira `event: error` (ADR 0010).
- **Conferido com a F3 assíncrona (2026-12-02):** o pedido continua sendo aceito (`202`); sem nenhum `large`, a tarefa vai para `failed` com o motivo, sem chamar modelo fraco (medido: ~11 s com os dois providers inteiros em `error_500`).

## Evidência

```bash
python3 scripts/comparar_modelos.py                     # large × mini nas quatro tarefas
scripts/ambiente.sh reset
scripts/ambiente.sh falha openai error_500 gpt-fake-large
scripts/ambiente.sh falha anthropic error_500 claude-fake-large
scripts/ambiente.sh chamar F1                           # 200 com gpt-fake-mini no /admin/calls
scripts/ambiente.sh chamar F4                           # 503, nenhuma chamada a mini
scripts/ambiente.sh calls
scripts/ambiente.sh reset
```
