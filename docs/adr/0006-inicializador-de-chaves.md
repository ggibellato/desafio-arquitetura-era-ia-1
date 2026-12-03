# 0006. Criar as chaves virtuais com um serviço inicializador no compose

- Status: aceita
- Data: 2026-12-02
- Nível: software

## Contexto

As chaves virtuais (ADR 0004) precisam existir assim que o ambiente sobe, sem nenhum passo manual (enunciado, requisito 5), porque o corretor sobe tudo com um comando e já usa a aplicação. No LiteLLM v1.102.1 elas não podem ser declaradas no `config.yaml`: só nascem pela API `/key/generate`, chamada com a chave mestra depois que o gateway e o banco estão prontos. Cada serviço novo no compose precisa de ADR (enunciado, "Restrições").

## Opções consideradas

1. **Serviço inicializador** (`gateway-init`) que roda uma vez, cria ou atualiza as chaves e termina; a aplicação só sobe depois que ele termina com sucesso.
2. **Wrapper no entrypoint do gateway:** o comando do gateway vira um script que sobe o LiteLLM em segundo plano e cria as chaves.
3. **A aplicação cria a própria chave ao iniciar.** Exigiria dar a chave mestra à aplicação, que é o que a governança quer evitar.

## Decisão

Opção 1.

- `gateway-init` usa a mesma imagem do gateway (que tem Python), sem imagem nova, e roda `gateway/init_keys.py` (só biblioteca padrão), montado só para leitura.
- Espera o gateway saudável (`depends_on`) e o banco conectado (`/health/readiness` com `db: connected`).
- Para cada chave: se não existe, cria com o valor fixo do `.env`; se existe, reaplica os limites declarados no script, que é a fonte da verdade dos limites.
- O `app` depende dele com `condition: service_completed_successfully`. Testado antes de adotar: o `docker compose up --wait` (Compose v5.7) aceita um serviço que termina com código 0.

A opção 2 juntaria duas responsabilidades no container do gateway, e cada `docker compose restart gateway` (troca de modelo) rodaria o script de novo dentro dele. A opção 3 contraria o ADR 0004.

## Consequências

- `docker compose down -v && docker compose up -d --build --wait` deixa as chaves prontas, sem comando extra (medido: cerca de 47 s até tudo saudável).
- Mudar um limite é editar `gateway/init_keys.py` e rodar `docker compose up -d gateway-init` (ele reaplica e termina); a aplicação não é reiniciada.
- O `docker compose ps -a` mostra `gateway-init` como `Exited (0)`: é o estado esperado, não uma falha.
- Se a criação falhar, o `gateway-init` termina com erro e o `app` não sobe: a falha aparece na subida, e não na primeira requisição.
- A chave mestra fica restrita ao gateway e ao `gateway-init`.

### Atualizar limites e rotacionar chaves

- **Mudar limites** (orçamento, período, rpm, capacidades): editar `gateway/init_keys.py` e rodar `docker compose up -d gateway-init`. O script encontra a chave e reaplica os limites (`/key/update`); o valor da chave não muda e a aplicação não é reiniciada.
- **Rotacionar** (trocar o valor de uma chave): trocar o valor no `.env` (ex.: `HELPDESK_GATEWAY_KEY=sk-helpdesk-app-0002`) e rodar `docker compose up -d gateway-init app`. O `gateway-init` cria a chave nova; o `app` é recriado, porque a chave chega a ele pelo ambiente do container (um `restart` reaproveitaria o ambiente antigo).
- **Limitação aceita: a rotação não revoga a chave antiga.** O `gateway-init` cria e atualiza, mas não apaga: a chave anterior continua válida no gateway até ser revogada à mão, com a chave mestra, de dentro do container do gateway:

  ```bash
  docker compose exec -T gateway python -c "import json,os,sys,urllib.request as u; r=u.Request('http://127.0.0.1:4000/key/delete', data=json.dumps({'keys':[sys.argv[1]]}).encode(), headers={'Authorization':'Bearer '+os.environ['LITELLM_MASTER_KEY'],'Content-Type':'application/json'}); print(u.urlopen(r).read().decode())" sk-helpdesk-app-0001
  ```

  Resposta: `{"deleted_keys":[...]}`; a partir daí, a chave antiga recebe `401`. Testado com uma chave descartável. Fechar isso no próprio `gateway-init` (revogar as chaves do mesmo alias com valor diferente do `.env`) foi considerado e deixado de fora: o enunciado não pede rotação, e o passo manual só existe quando se rotaciona.
- A rotação automática do LiteLLM (`auto_rotate`, `rotation_interval`) **não serve** a este desenho: o gateway trocaria o valor da chave sozinho, e a aplicação, que recebe o valor fixo do `.env`, passaria a receber `401`.

## Evidência

```bash
docker compose ps -a gateway-init       # Exited (0)
docker compose logs gateway-init        # chave helpdesk-app criada: {'max_budget': 50.0, 'budget_duration': '30d', 'rpm_limit': 600} ...
```
