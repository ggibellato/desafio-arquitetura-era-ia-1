# 0007. Limitar o gasto com IA do helpdesk a US$ 50 por mês

- Status: aceita
- Data: 2026-12-02
- Nível: corporativa

## Contexto

Na `v1`, nada limitava o gasto com IA: o diagnóstico mostrou que um único pedido do relatório do mês, mesmo terminando em `504` na borda, segue gastando por cerca de 6 minutos (34 chamadas, cerca de US$ 0,85; Dor 1 do README). Um bug, um laço ou um cliente insistente pode transformar isso em gasto sem teto, e só apareceria na fatura do provider. Com o gateway, gasto e uso passam a ser controlados num lugar só (enunciado, requisito 5), por chave (ADR 0004).

## Opções consideradas

1. **Teto mensal na chave da aplicação** (orçamento com período de 30 dias) e um limite de requisições por minuto.
2. **Sem teto**, só acompanhamento do gasto no gateway.
3. **Teto apertado** (ex.: US$ 5 por mês).

## Decisão

Opção 1: a chave do helpdesk tem orçamento de **US$ 50 a cada 30 dias** e limite de **600 requisições por minuto**. Valores declarados em `gateway/init_keys.py`.

A conta que sustenta o valor: o relatório do mês custou cerca de US$ 0,85; US$ 50 cobrem cerca de 58 relatórios mensais completos por mês, ou centenas de milhares de classificações (cerca de US$ 0,00015 cada). É folga para a operação normal e um teto para o descontrole. As 600 requisições por minuto ficam muito acima do uso esperado de um helpdesk e servem de freio a laço, não de cota.

A opção 2 só mostraria o problema depois. A opção 3 pararia o helpdesk em operação normal.

## Consequências

- Gasto com IA do helpdesk limitado a cerca de US$ 50 por período de 30 dias; ao estourar, o gateway recusa (`429`) até o período virar, e **as quatro features param de usar IA**. Essa é a escolha explícita: parar é preferível a gasto sem teto.
- O teto pode ser ultrapassado em até uma chamada, porque o orçamento é conferido contra o gasto já acumulado (ADR 0004).
- Mudar o teto é editar `gateway/init_keys.py` e rodar `docker compose up -d gateway-init`, sem reiniciar a aplicação.
- O comportamento das features quando o gateway recusa (mensagem ao usuário, falha explícita) é tratado nas decisões de resiliência e de modo de execução.

## Evidência

```bash
docker compose logs gateway-init | grep helpdesk-app    # max_budget 50.0, budget_duration 30d, rpm_limit 600
docker compose exec gateway-db psql -U litellm -d litellm -c 'select key_alias, max_budget, budget_duration, rpm_limit, spend from "LiteLLM_VerificationToken";'
```
