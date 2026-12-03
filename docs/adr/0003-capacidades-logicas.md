# 0003. Definir uma capacidade lógica por feature, nomeada pelo propósito

- Status: aceita
- Data: 2026-12-01
- Nível: solução

## Contexto

Com o gateway (ADR 0002), a aplicação só conhece nomes lógicos; nenhum nome de modelo físico (`gpt-fake-*`, `claude-fake-*`) pode aparecer em `app/` (enunciado, requisito 5), e trocar o modelo de uma capacidade tem de exigir só a configuração do gateway (enunciado, requisito 5). Na `v2-decoupled`, cada capacidade tem um modelo `large` por trás, porque um `mini` muda as saídas que a suíte de caracterização fixou (enunciado, requisito 4).

Fatos que pesam na granularidade:

- O fallback com modelo fraco é decidido feature por feature (enunciado, requisito 5).
- Na `v1`, F1 e F4 usam o mesmo modelo (`gpt-fake-large`), e F2 e F3 o mesmo (`claude-fake-large`).
- No reconhecimento do provider simulado, antes da refatoração, o `gpt-fake-mini` acertou a classificação da F1 mas errou a extração da F4 quando havia uma nota fiscal de 6 dígitos antes do pedido (devolveu `#530720` em vez de `#605065`), um erro que passa na validação de formato da aplicação. F1 e F4 podem precisar de políticas diferentes mesmo usando o mesmo modelo.

## Opções consideradas

1. **Uma capacidade por feature**, nome pelo propósito.
2. **Uma por tipo de tarefa** (ex.: saída curta estruturada para F1 e F4, texto longo para F2 e F3).
3. **Uma por tamanho ou modelo** (ex.: `large-openai`, `large-anthropic`).

## Decisão

Opção 1. Os nomes dizem "para quê", não "qual modelo":

| Capacidade | Feature | Modelo físico hoje | Tarefa no provider |
|---|---|---|---|
| `ticket-classification` | F1 Classificar ticket | `openai/gpt-fake-large` | `classify` |
| `reply-suggestion` | F2 Sugerir resposta | `anthropic/claude-fake-large` | `suggest` |
| `topics-report` | F3 Relatório de temas | `anthropic/claude-fake-large` | `topics` |
| `order-extraction` | F4 Extrair dados do pedido | `openai/gpt-fake-large` | `extract` |

O modelo físico de cada capacidade mantém o da `v1` (mesmo provider), para a suíte continuar passando sem alteração.

## Consequências

- Cada feature pode ter modelo, fallback, orçamento e limite próprios no gateway, sem tocar na aplicação: é o que permite, na política de fallback com modelo fraco, a F4 falhar explicitamente sem `large` enquanto outra feature cai para um `mini`, se for o caso.
- Quando o modelo de uma capacidade trocar, o nome continua verdadeiro, porque ele descreve o uso e não o modelo.
- Pior: quatro entradas na configuração, duas a duas apontando hoje para o mesmo modelo; uma troca que valha para F1 e F4 juntas precisa ser feita nas duas.
- A opção 2 obrigaria F1 e F4 a compartilhar a política de fallback; a opção 3 faria o nome mentir (ou a aplicação mudar) a cada troca de modelo.

## Evidência

```bash
curl -s -X POST localhost:8090/admin/reset
# uma chamada a cada capacidade pelo gateway (de dentro da rede do compose), depois:
curl -s "localhost:8090/admin/calls?last=4"
# classify → gpt-fake-large, suggest → claude-fake-large, topics → claude-fake-large, extract → gpt-fake-large
grep -n "model_name\|model:" gateway/config.yaml
```
