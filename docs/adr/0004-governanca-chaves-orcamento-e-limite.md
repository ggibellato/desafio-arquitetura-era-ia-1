# 0004. Governar o uso de IA no gateway com chaves virtuais, orçamento e limite de requisições

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

O enunciado exige governança mínima no gateway: pelo menos uma chave com orçamento e uma com limite de requisições, e uma requisição fora do limite recusada antes de chegar ao provider (requisito 5 e "Critérios de Aceite"). Na `v2-decoupled`, a aplicação usava a chave mestra do gateway (ADR 0002), que não tem orçamento nem limite e ainda dá poder de administração a quem a tem.

Fatos que pesam (LiteLLM v1.102.1, conferidos na imagem e medidos):

- Chave virtual, orçamento (`max_budget`, `budget_duration`) e limite (`rpm_limit`) existem por chave, mas exigem o banco do gateway (ADR 0005).
- Chaves virtuais não podem ser declaradas no `config.yaml`: nascem pela API `/key/generate`, que aceita um valor fixo de chave.
- Sem preço declarado por modelo, o gateway calcula custo zero e nenhum orçamento estoura (enunciado, requisito 5).

## Opções consideradas

1. **Chaves por finalidade:** uma chave para a aplicação, com os limites de produção, e chaves separadas para demonstrar as recusas.
2. **Uma chave só para tudo**, com orçamento e limite baixos o bastante para o roteiro estourar.
3. **Continuar com a chave mestra** na aplicação e governar só chaves de demonstração.

## Decisão

Opção 1. Três chaves virtuais, criadas pelo `gateway-init` (ADR 0006), com os limites declarados em `gateway/init_keys.py`:

| Chave | Uso | Orçamento | Limite | Capacidades |
|---|---|---|---|---|
| `helpdesk-app` (`HELPDESK_GATEWAY_KEY`) | a aplicação | US$ 50 a cada 30 dias (ADR 0007) | 600 req/min | as 4 |
| `roteiro-orcamento` (`GOVERNANCE_BUDGET_KEY`) | roteiro: recusa por orçamento | US$ 0,0001 | — | `ticket-classification` |
| `roteiro-limite` (`GOVERNANCE_RPM_KEY`) | roteiro: recusa por limite | — | 2 req/min | `ticket-classification` |

- A aplicação passa a usar a própria chave virtual; a chave mestra fica só com o `gateway-init`.
- Cada chave só acessa as capacidades de que precisa (`models`).
- O preço por token de cada modelo está em `gateway/config.yaml`, da tabela do provider simulado.

A opção 2 faria o roteiro derrubar o helpdesk: estourar o orçamento ou o limite da única chave recusaria também as features. A opção 3 deixaria a aplicação sem governança e com poder de administração.

## Consequências

- As recusas acontecem no gateway, antes do provider: `429` com a mensagem do gateway e nenhuma chamada nova no `/admin/calls`.
- **O orçamento é conferido antes da chamada, contra o gasto acumulado até ali.** Medido: com orçamento de US$ 0,0001, a 1ª classificação passa (gasto 0) e custa US$ 0,0001475; a 2ª é recusada. Um orçamento pode ser ultrapassado em até uma chamada. Para a chave da aplicação (US$ 50), isso significa no máximo uma chamada além do teto, não um bloqueio preciso ao centavo.
- O gasto é gravado no banco em lote (o `/key/info` mostrou 0,0 logo depois da 1ª chamada), mas a recusa usa o custo atualizado em memória.
- O gasto da chave de orçamento não tem período: depois da primeira execução do roteiro, ela já começa recusando. Repetir a sequência completa exige subir do zero (`down -v`).
- O roteiro não afeta o helpdesk, porque usa chaves diferentes da chave da aplicação.
- Com o banco conectado, uma chave inexistente passa a ser recusada com `401` (sem banco, era `400 "No connected db."`, ADR 0002).

## Evidência

```bash
docker compose logs gateway-init        # chave helpdesk-app/roteiro-orcamento/roteiro-limite criada (ou atualizada)
scripts/ambiente.sh reset
scripts/ambiente.sh gateway sk-roteiro-orcamento-0001   # 200 e, na seguinte, 429 Budget has been exceeded!
scripts/ambiente.sh gateway sk-roteiro-limite-0001      # 200, 200, 429 Rate limit exceeded
scripts/ambiente.sh calls                               # as recusas não aparecem
scripts/ambiente.sh chamar F1                           # o helpdesk continua respondendo
```
