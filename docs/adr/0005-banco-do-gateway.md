# 0005. Acrescentar um Postgres como banco do gateway

- Status: aceita
- Data: 2026-12-02
- Nível: software

## Contexto

O requisito de governança exige uma chave com orçamento e outra com limite de requisições (enunciado, requisito 5). No LiteLLM (ADR 0002), chaves virtuais, orçamento e gasto por chave só existem com um banco conectado: sem ele, `/key/generate` não funciona e qualquer chave diferente da mestra é recusada com `400 "No connected db."`. O enunciado já antecipa isso (requisito 5) e exige um ADR para cada serviço novo no compose (enunciado, "Restrições").

## Opções consideradas

1. **Postgres** (`postgres:17-alpine`) como serviço `gateway-db`, com volume nomeado.
2. **Banco gerenciado externo.** Fora de questão: o fluxo do avaliador não pode depender de serviço externo (enunciado, "Restrições").
3. **Sem banco**, só chave mestra. Não atende o requisito de governança.

## Decisão

Opção 1. O serviço `gateway-db` usa a imagem pública `postgres:17-alpine`, guarda os dados no volume nomeado `gateway-db`, tem healthcheck com `pg_isready` e só é acessível pela rede interna do compose. O gateway recebe `DATABASE_URL` e só sobe depois do banco saudável. A senha vem do `.env` (`GATEWAY_DB_PASSWORD`, valor de desenvolvimento no `.env.example`).

O schema não precisa de passo manual: com `DATABASE_URL`, o LiteLLM aplica as migrações do Prisma ao iniciar (conferido no `proxy_cli.py` da imagem, `PrismaManager.setup_database`).

## Consequências

- Habilita chaves virtuais, orçamento, limite e o registro de gasto por chave (ADR 0004).
- Mais um serviço para subir e vigiar; a subida do zero passou a levar cerca de 47 s (medido com `down -v && up -d --build --wait`), por causa das migrações do gateway.
- O gasto e as chaves sobrevivem a `docker compose down` e a reinícios; só `down -v` (que apaga o volume) volta ao estado inicial.
- O gateway agora depende do banco para autenticar as chaves virtuais: banco fora do ar significa chaves virtuais recusadas.

## Evidência

```bash
docker compose ps gateway-db                                        # (healthy)
docker compose exec gateway-db psql -U litellm -d litellm -c 'select key_alias, max_budget, rpm_limit, spend from "LiteLLM_VerificationToken";'
```
