# 0002. Colocar o LiteLLM Proxy como AI Gateway entre a aplicação e os providers

- Status: aceita
- Data: 2026-12-01
- Nível: solução

## Contexto

Na `v1-coupled`, a aplicação chama os SDKs dos providers direto (`app/helpdesk/llm.py`), com as chaves dos providers e o nome físico de cada modelo no código (`app/helpdesk/config.py`). O diagnóstico do README mostra o custo disso: trocar um modelo exige mudar código e reconstruir a aplicação (Dor 4), e com um provider fora do ar a feature cai sem tentar o outro (Dor 3). Na métrica, `llm` e `config` estão na zona de dor (ADR 0001).

O enunciado pede um gateway como serviço `gateway` no compose, com configuração versionada em `gateway/` (EXERCICIO.md:235), que entregue capacidades lógicas, credenciais fora da aplicação, troca de modelo por configuração, governança, resiliência e fallback (EXERCICIO.md:237-242). Na `v2-decoupled`, o mínimo é a aplicação chamar os modelos só pelo gateway, com nomes lógicos e uma chave do próprio gateway (EXERCICIO.md:226).

## Opções consideradas

1. **LiteLLM Proxy** (`ghcr.io/berriai/litellm:v1.102.1`) como serviço próprio no compose. Fala o formato OpenAI com a aplicação e traduz para OpenAI e Anthropic; tem nomes lógicos (`model_name`), chave mestra, chaves virtuais com orçamento e limite, retries e fallbacks na configuração. A versão foi testada contra o provider simulado (`provider-fake/README.md`, seção "Usando com o LiteLLM Proxy").
2. **Biblioteca dentro da aplicação** (ex.: o SDK do LiteLLM importado em `app/`). Sem serviço a mais, mas as chaves dos providers continuariam no ambiente do `app`, o que a restrição proíbe (EXERCICIO.md:285), e trocar modelo exigiria reiniciar a aplicação (EXERCICIO.md:239).
3. **Outro gateway em contêiner** (outra imagem pública de AI gateway). Possível, mas sem a versão já testada contra o provider simulado e com mais risco de passar tempo em ferramenta, e não em arquitetura.

## Decisão

Opção 1. O LiteLLM Proxy roda como serviço `gateway`, na rede interna do compose, sem porta publicada.

**Posição:** atrás da aplicação e na frente dos providers. Ele é o único caminho de saída para os modelos; a borda continua só na frente da aplicação.

```
cliente → edge (8000) → app (8080) → gateway (4000) → provider-fake (8090)
```

- A configuração está em `gateway/config.yaml`, montada como somente leitura. As chaves dos providers são referenciadas como `os.environ/FAKE_OPENAI_KEY` e `os.environ/FAKE_ANTHROPIC_KEY` e chegam só ao ambiente do serviço `gateway`.
- A aplicação fala com o gateway pelo endpoint compatível com OpenAI (`/chat/completions`), com o nome lógico no campo `model` (ADR 0003). Recebe `GATEWAY_URL` e `GATEWAY_API_KEY` pelo compose.
- Autenticação da aplicação, por enquanto: a **chave mestra** do gateway (`LITELLM_MASTER_KEY`). Escolha do usuário, para manter a Etapa 7 pequena e cumprir o mínimo da `v2-decoupled` sem banco. Na Etapa 11 (governança), a aplicação passa a usar uma chave virtual com orçamento e limite, e esta seção é revista.
- O `app` só sobe depois do `gateway` saudável (`depends_on` com `condition: service_healthy`; healthcheck em `/health/liveliness`).

## Consequências

- Melhor: modelo físico, endereço e chave de cada provider ficam num lugar só, fora da aplicação; trocar modelo vira mudar `gateway/config.yaml` e reiniciar só o `gateway`.
- Pior: um serviço a mais no caminho de cada chamada, com seu próprio tempo de subida e seus próprios modos de falha.
- Enquanto a aplicação usar a chave mestra, ela tem poder de administração no gateway (criar chaves, ler configuração). Aceito até a Etapa 11.
- Sem banco, uma chave desconhecida é recusada com `400 "No connected db."` (o LiteLLM tenta procurá-la como chave virtual); sem chave, `401`. Nos dois casos a requisição não chega ao provider.
- Chaves virtuais e orçamento exigem um banco (Postgres), que entra na Etapa 11 com ADR próprio.
- Retries configurados no gateway e num SDK usado pela aplicação se multiplicam (EXERCICIO.md:246): a forma de a aplicação chamar o gateway é decidida na Etapa 8 com isso em vista.

## Evidência

```bash
docker compose ps gateway                       # (healthy)
curl -s -X POST localhost:8090/admin/reset
docker compose exec -T app python -c "import json,urllib.request; b=json.dumps({'model':'ticket-classification','messages':[{'role':'user','content':'TASK: classify\nMeu pedido #481516 não chegou'}]}).encode(); r=urllib.request.urlopen(urllib.request.Request('http://gateway:4000/chat/completions',data=b,headers={'Content-Type':'application/json','Authorization':'Bearer sk-gateway-master-0001'})); print(json.load(r)['model'])"
curl -s "localhost:8090/admin/calls?last=1"     # provider openai, model gpt-fake-large
docker compose exec gateway env | grep FAKE_    # as chaves dos providers estão no gateway
```
