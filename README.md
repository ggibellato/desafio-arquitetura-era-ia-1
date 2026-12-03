# Helpdesk com IA: da integração frágil à arquitetura resiliente

Solução do desafio *"Da integração frágil à arquitetura resiliente: IA em produção num helpdesk"* (módulo Arquitetura na Era da IA). O enunciado completo está no repositório base: <https://github.com/devfullcycle/desafio-arquitetura-era-ia-1>.

## Visão geral

O helpdesk tem quatro features com IA, e na versão recebida cada uma chamava o SDK do provider direto, com o modelo físico e as chaves no código. A solução mediu esse acoplamento (Main Sequence), refatorou a aplicação com um agente de IA usando testes de caracterização e a métrica como juízes, e colocou um AI Gateway (LiteLLM) entre a aplicação e os providers. A aplicação pede **capacidades lógicas** (uma por feature) com uma chave virtual própria; o gateway decide o modelo físico, guarda as chaves dos providers, aplica orçamento e limite de requisições, e concentra timeout, retry e fallback. Cada feature roda no modo que o contrato dela pede: classificação (F1) e extração (F4) síncronas, sugestão de resposta (F2) em streaming e relatório de temas (F3) assíncrono. Cada decisão está num ADR (ver "Mapa de decisões").

**Quando um provider cai**, o gateway tenta o primário no máximo 2 vezes em erro (1 em timeout) e passa para o modelo equivalente do outro provider, que dá a mesma resposta: o cliente não percebe, só o `/admin/calls` mostra o desvio. Se os dois modelos `large` caem, a classificação e a sugestão seguem com um modelo menor (`mini`), porque há alguém esperando e o `mini` acerta essas tarefas; a extração do pedido falha explicitamente (`503`), porque alimenta uma automação sem revisão humana e o `mini` erra o número do pedido; e o relatório, que ninguém está esperando, termina em `failed` com o motivo, para ser pedido de novo. Nenhuma feature fica pendurada nem termina em `504` da borda.

## Diagnóstico da v1

Medido em 2026-12-01 contra a aplicação recebida (`app/` idêntico ao commit `a1aedd7` do repositório base), sempre pela borda (`localhost:8000`). Cada cenário começa com `curl -s -X POST localhost:8090/admin/reset`. Os modelos e os números de tokens vêm do `/admin/calls`. Os arquivos citados (`app/helpdesk/llm.py`, `config.py` etc.) são os da tag [`v1-coupled`](https://github.com/ggibellato/desafio-arquitetura-era-ia-1/tree/v1-coupled/app/helpdesk); `llm.py` e `config.py` deixaram de existir na refatoração.

Antes das dores, um fato que explica várias delas: o app cria os clientes dos SDKs sem configurar timeout nem retries (`app/helpdesk/llm.py:8-9`), então valem os padrões dos pacotes instalados na imagem (`openai 3.19.0` e `anthropic 1.8.0`, arquivo `_constants.py` de cada um):

| SDK | Timeout de leitura | Timeout de conexão | Retries | Espera entre tentativas | Repete quando |
|---|---|---|---|---|---|
| `openai` 3.19.0 | 600 s | 5 s | 2 (3 tentativas) | 0,5 s × 2ⁿ, até 8 s, com jitter (ou o `Retry-After`) | 408, 409, 429, ≥ 500 |
| `anthropic` 1.8.0 | 600 s (`10 * 60`) | 5 s | 2 (3 tentativas) | igual | igual |

A borda encerra com `504` quando a aplicação passa 30 s sem enviar nenhum byte (`proxy_read_timeout 30s`, `edge/nginx.conf:21`). O timeout dos SDKs é 20 vezes maior que o da borda.

### Dor 1 — O relatório do mês não chega

```bash
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}' -w '\n%{http_code} %{time_total}s\n'
# depois, por alguns minutos:
curl -s "localhost:8090/admin/calls?last=5000"
```

**Observado:**
- A borda devolve `504 Gateway Time-out` em **32,4 s**. O cliente não recebe nada.
- O app **continua trabalhando**: o `/admin/calls` mostra 34 chamadas `topics` ao `claude-fake-large`, todas `200`, a primeira recebida às 09:52:28 e a última às 09:58:14 (o `504` saiu às 09:53:01). São quase **6 minutos de trabalho depois que o cliente desistiu**.
- Tokens pagos por um relatório que ninguém recebe: 222.114 de entrada e 12.162 de saída, cerca de **US$ 0,85** pelos preços do `claude-fake-large` (US$ 3/1M de entrada e US$ 15/1M de saída).
- Com um período curto a feature funciona: 1 dia (137 tickets, 1 lote) responde `200` em 10,5 s.

**Causa no código:**
- `app/helpdesk/report.py:15-18`: os 5.000 tickets viram 34 lotes de 150 (`config.TICKETS_PER_CALL`, `app/helpdesk/config.py:18`), chamados um depois do outro (cerca de 10 s cada) dentro da requisição HTTP.
- `app/helpdesk/main.py:30-32`: a rota é síncrona e só responde quando o último lote termina, sem enviar nenhum byte antes. O tempo total (~6 min) nunca cabe nos 30 s da borda.
- Nada liga o fim da conexão ao trabalho: quando a borda desiste, a função continua até o fim e as chamadas ao provider seguem sendo pagas.

### Dor 2 — A sugestão deixa o atendente olhando uma tela parada

```bash
curl -sN -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}' \
  -D - -o /dev/null -w '%{http_code} primeiro_byte=%{time_starttransfer}s total=%{time_total}s\n'
```

**Observado:**
- `200`, `Content-Type: application/json` e `Content-Length: 2606`.
- Primeiro byte em **17,2 s**, igual ao total (17,2 s): nada aparece até o texto inteiro chegar de uma vez.
- No `/admin/calls`: `anthropic`, `claude-fake-large`, `suggest`, `stream: false`, 606 tokens de saída em 15.951 ms. A conta do provider fecha com isso: 0,8 s até o primeiro token + 606 tokens ÷ 40 tokens/s ≈ 16 s.

**Causa no código:**
- `app/helpdesk/llm.py:20-26`: `call_anthropic` usa `messages.create` sem streaming e devolve só o texto completo (`response.content[0].text`).
- `app/helpdesk/suggestion.py:6` espera esse texto inteiro, e `app/helpdesk/main.py:20-22` devolve um JSON único. O tempo de geração do texto longo vira tempo de tela vazia.

### Dor 3 — Com um provider fora do ar ou travado, parte do helpdesk para

**Provider fora do ar** (`error_500`):

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" -d '{"provider": "openai", "mode": "error_500"}'
# F1, F4 e F2 pela borda; depois o mesmo com {"provider": "anthropic", "mode": "error_500"} para F2 e F3
curl -s "localhost:8090/admin/calls?last=20"
```

**Observado (fora do ar):**

| Provider derrubado | F1 classificação | F4 extração | F2 sugestão | F3 relatório (1 dia) |
|---|---|---|---|---|
| `openai` em `error_500` | `500 Internal Server Error` em 1,5 s | `500` em 1,5 s | `200` (não depende do openai) | — |
| `anthropic` em `error_500` | — | — | `500` em 1,6 s | `500` em 1,5 s |

- Cada requisição que falha gera **3 chamadas** ao mesmo modelo no `/admin/calls`, por exemplo `gpt-fake-large classify 500` às 09:53:21.294, 09:53:21.759 e 09:53:22.719. São os 2 retries padrão do SDK, todos no provider que está fora.
- O outro provider, que estava saudável e tem um modelo equivalente, nunca é tentado. Metade do helpdesk para junto com cada provider.
- A resposta de erro é o texto `Internal Server Error`, não um JSON do contrato. A exceção do SDK (`openai.InternalServerError`) estoura sem tratamento (log do serviço `app`).

**Provider travado** (`timeout`: o provider segura a conexão por 300 s sem enviar bytes e então responde `504`):

```bash
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "openai", "model": "gpt-fake-large", "mode": "timeout"}'
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}' \
  -w '\n%{http_code} %{time_total}s\n'
curl -s "localhost:8090/admin/calls?last=20"   # acompanhar por ~16 minutos
```

**Observado (travado):**
- A borda devolve `504` em **32,4 s** para a F1. A F4, chamada no mesmo cenário, também recebe `504` em 32,4 s.
- No `/admin/calls`, a mesma requisição da F1 gera **3 tentativas de 300 s cada** (`gpt-fake-large classify 504`, `duration_ms` 300002) às 09:53:56, 09:59:20 e 10:04:44. A app fica presa nessa requisição por quase **16 minutos** depois que o cliente já recebeu o `504`.

**Causa no código:**
- `app/helpdesk/classification.py:11` e `app/helpdesk/extraction.py:12` chamam `llm.call_openai`; `app/helpdesk/suggestion.py:6` e `app/helpdesk/report.py:18` chamam `llm.call_anthropic`. Cada feature está amarrada a um provider fixo, sem alternativa.
- `app/helpdesk/llm.py:8-9`: clientes sem `timeout` e sem `max_retries`, então 600 s de espera por tentativa e 3 tentativas no mesmo destino, muito além dos 30 s da borda.
- Nenhuma rota trata a exceção do SDK (`app/helpdesk/main.py:15-32`), por isso o erro sai como `500` genérico.

### Dor 4 — Trocar o modelo de uma feature exige mudar código e reconstruir a aplicação

Demonstração com uma alteração **temporária**, desfeita em seguida (enunciado, requisito 1):

```bash
# 1) troca o modelo da F1 no código
sed -i 's/^CLASSIFICATION_MODEL = "gpt-fake-large"/CLASSIFICATION_MODEL = "gpt-fake-mini"/' app/helpdesk/config.py
# 2) só reiniciar não muda nada
docker compose restart app
# 3) só o rebuild faz valer
docker compose up -d --build --wait app
# 4) desfaz
git checkout -- app/helpdesk/config.py && docker compose up -d --build --wait app
```

**Observado** (uma chamada da F1 depois de cada passo, conferida no `/admin/calls`):

| Passo | Modelo no `/admin/calls` | F1 |
|---|---|---|
| Estado inicial | `gpt-fake-large` | `200` em 1,15 s |
| `config.py` alterado + `docker compose restart app` | **`gpt-fake-large`** (a troca não valeu) | `200` em 1,20 s |
| `docker compose up -d --build --wait app` | `gpt-fake-mini` | `200` em 0,44 s |
| Alteração desfeita + rebuild | `gpt-fake-large` | `200` em 1,19 s |

Trocar um modelo vira mudança de código, rebuild da imagem e recriação do container `app`, que derruba as quatro features durante a troca. Trocar de **provider** seria ainda pior, porque exige mudar a função chamada (`call_openai` ↔ `call_anthropic`) no código da feature.

**Causa no código:**
- `app/helpdesk/config.py:10-13`: os nomes dos modelos físicos estão escritos no código.
- `app/Dockerfile` copia `helpdesk/` para dentro da imagem (`COPY helpdesk ./helpdesk`), então só um rebuild leva a mudança ao container.
- `app/helpdesk/classification.py:11` (e as demais features) escolhem o provider pela função que chamam. As chaves dos providers também ficam na aplicação (`app/helpdesk/config.py:3-4`, via `env_file: .env` do serviço `app` em `compose.yaml`).

## Como rodar

Subida (o comando oficial):

```bash
cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

A porta de entrada é a borda (`edge`, nginx) em `http://localhost:8000`. O provider simulado fica em `http://localhost:8090`, com os endpoints de administração (`/admin/failures`, `/admin/calls`, `/admin/reset`). A aplicação (`app:8080`) só é acessível dentro da rede do compose.

### Testes de caracterização

Fixam o comportamento da aplicação recebida (tag `v1-coupled`) pela API HTTP, pela borda: status, `Content-Type` e o corpo inteiro das 4 features, com casos de erro de entrada. A suíte é idêntica nas tags `v1-coupled` e `v2-decoupled` e passa nas duas. Na `main`, os testes da F2 e da F3 seguem o contrato novo (streaming e assíncrono), mas comparam o resultado com as mesmas respostas gravadas na `v1`: o texto da sugestão e o relatório não mudaram, só a forma de entrega. Com o ambiente no ar, num venv com Python 3.12:

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r tests/requirements.txt
pytest tests/characterization -q
```

A suíte começa com um `POST /admin/reset` no provider simulado (modo normal). Para apontar para outro endereço, use `HELPDESK_URL` (padrão `http://localhost:8000`) e `PROVIDER_URL` (padrão `http://localhost:8090`). As respostas longas (sugestão da F2 e relatório de um dia da F3) ficam gravadas em `tests/characterization/esperado/`.

### Testes da `main`

O que a `main` acrescentou (modos de execução, fallback, falha explícita e tempos) fica em `tests/main/`, também pela borda, usando os endpoints `/admin` do provider simulado para provocar falhas (cada teste zera o provider antes e depois). Leva cerca de 3,5 minutos, porque inclui o relatório do mês e os cenários com provider travado:

```bash
pytest tests/main -q
```

### Métrica de acoplamento

Mede qualquer `app/helpdesk/` com a régua do requisito 3 e grava `metrics/results/<nome>.csv` (`component,ca,ce,i,a,d`) e `metrics/results/<nome>.png` (gráfico A × I com a Main Sequence). O código medido é lido com `ast`, sem ser importado.

```bash
pip install -r metrics/requirements.txt
python metrics/coupling.py app/helpdesk --name main
```

Para medir uma tag, rode o script desta branch sobre um checkout dela:

```bash
git worktree add ../v1 v1-coupled
python metrics/coupling.py ../v1/app/helpdesk --name v1-coupled
git diff --exit-code metrics/results/v1-coupled.csv   # sem diferença: a medição versionada é reprodutível
```

Atalhos opcionais para o dia a dia, em [`scripts/ambiente.sh`](scripts/ambiente.sh) (bash; requer `docker compose` e `curl`, e `python3` só para formatar o `/admin/calls`):

| Comando | O que faz |
|---|---|
| `scripts/ambiente.sh subir` | cria o `.env` se faltar e roda o comando oficial acima |
| `scripts/ambiente.sh status` | serviços, portas e saúde da borda e do provider |
| `scripts/ambiente.sh parar` | `docker compose down` (mantém volumes) |
| `scripts/ambiente.sh reset` | `POST /admin/reset` no provider simulado |
| `scripts/ambiente.sh calls [N]` | últimas N chamadas do `/admin/calls`, em tabela |
| `scripts/ambiente.sh falha PROVIDER MODO [MODELO]` | `POST /admin/failures` (ex.: `falha openai error_500 gpt-fake-large`) |
| `scripts/ambiente.sh logs [SERVIÇO]` | últimas linhas de log (padrão: `app`) |
| `scripts/ambiente.sh chamar F1\|F2\|F4 [TEXTO]` | chama a feature pela borda com o ticket `TK-00042` do enunciado (ou o texto dado; `TICKET_ID=...` troca o id) e mostra status, tempo até o primeiro byte, total e corpo |
| `scripts/ambiente.sh chamar F3 [INICIO] [FIM]` | relatório de temas pela borda (padrão: só `2026-08-01`; o mês é `2026-08-01 2026-08-31`) |
| `scripts/ambiente.sh gateway CHAVE [CAPACIDADE]` | chama o gateway direto com uma chave virtual, de dentro do container `app` (o gateway não é publicado no host); padrão `ticket-classification` |

Exemplo, derrubando um provider e conferindo para onde as chamadas foram:

```bash
scripts/ambiente.sh reset
scripts/ambiente.sh falha openai error_500
scripts/ambiente.sh chamar F1
scripts/ambiente.sh calls 10
```

## Métrica

Main Sequence (Robert C. Martin), com a régua fixa do requisito 3 e as regras de leitura do [ADR 0001](docs/adr/0001-leitura-da-metrica.md). Zona de dor: A < 0,5, I < 0,5 e D ≥ 0,5 ao mesmo tempo.

### v1-coupled

![Main Sequence da v1-coupled](metrics/results/v1-coupled.png)

| Componente | Ca | Ce | I | A | D | Zona de dor? |
|---|---|---|---|---|---|---|
| `config` | 6 | 0 | 0,00 | 0,00 | 1,00 | **sim** |
| `schemas` | 5 | 0 | 0,00 | 0,00 | 1,00 | **sim** |
| `llm` | 4 | 1 | 0,20 | 0,00 | 0,80 | **sim** |
| `tickets` | 1 | 1 | 0,50 | 0,00 | 0,50 | não (I não é < 0,5) |
| `classification`, `extraction`, `suggestion` | 1 | 3 | 0,75 | 0,00 | 0,25 | não |
| `report` | 1 | 4 | 0,80 | 0,00 | 0,20 | não |
| `main` | 0 | 5 | 1,00 | 0,00 | 0,00 | não |

Fonte: [`metrics/results/v1-coupled.csv`](metrics/results/v1-coupled.csv). Leitura:

- Nenhuma classe abstrata em toda a aplicação (A = 0 em todos): as features dependem de coisas concretas, sem nenhum contrato no meio.
- `llm` está na zona de dor e é o problema central: quatro features dependem dele, e ele concentra o provider, o SDK e o formato de cada API. Qualquer troca de provider ou de SDK passa por ele e se propaga para as features. É o componente que vai chamar o gateway, por isso não pode ser declarado exceção (enunciado, requisito 3).
- `config` está na zona de dor porque todas as features e o `llm` leem dele nome de provider e de modelo, o detalhe mais volátil do sistema. Não é "estável por natureza": muda a cada troca de modelo (Dor 4).
- `schemas` está na zona pela fórmula: são os tipos de entrada e saída da API (modelos pydantic), concretos e importados por quase todos. Está declarado como estável por natureza no ADR 0001: só muda se o contrato externo mudar.

### v2-decoupled

![Main Sequence da v2-decoupled](metrics/results/v2-decoupled.png)

| Componente | Ca | Ce | I | A | D | Zona de dor? |
|---|---|---|---|---|---|---|
| `ports` | 6 | 0 | 0,00 | 1,00 | 0,00 | não |
| `schemas` | 5 | 0 | 0,00 | 0,00 | 1,00 | sim, exceção declarada (ADR 0001) |
| `adapters.gateway` | 1 | 1 | 0,50 | 0,00 | 0,50 | não (fronteira) |
| `tickets` | 1 | 1 | 0,50 | 0,00 | 0,50 | não (fronteira) |
| `classification`, `extraction`, `report`, `suggestion` | 1 | 2 | 0,67 | 0,00 | 0,33 | não |
| `main` | 0 | 7 | 1,00 | 0,00 | 0,00 | não |

Fonte: [`metrics/results/v2-decoupled.csv`](metrics/results/v2-decoupled.csv). O caminho até aqui (plano, piloto, revisões e o handoff para o agente) está em [`docs/refactoring-plan.md`](docs/refactoring-plan.md). Leitura:

- `config` e `llm`, os dois componentes que puxavam a v1 para a zona de dor, deixaram de existir. As features dependem só de `ports` (o que precisam de um modelo e da base de tickets) e de `schemas`.
- `ports` concentra os dependentes (Ca = 6) e é totalmente abstrata (A = 1): fica sobre a Main Sequence, como deve ficar quem é estável.
- O código que chama o gateway mora só em `adapters.gateway` (SDK `openai` com `max_retries=0`, timeout explícito e `max_tokens` de 2000, o mesmo limite da v1), e só o ponto de composição (`main`) o importa. `tickets` é o adaptador de leitura do arquivo de tickets.
- `adapters.gateway` e `tickets` ficam na fronteira (I = 0,50, D = 0,50) por natureza: só `main` os monta e cada um só depende da porta que implementa. Não foram acrescentados imports para baixar esse número.
- As features subiram de D 0,20–0,25 para 0,33 com uma dependência melhor (uma abstração no lugar de dois módulos concretos e voláteis). O critério de pronto é a zona de dor, não o D de cada componente (revisão 2 do plano).

### main

![Main Sequence da main](metrics/results/main.png)

| Componente | Ca | Ce | I | A | D | Zona de dor? |
|---|---|---|---|---|---|---|
| `ports` | 8 | 0 | 0,00 | 0,80 | 0,20 | não |
| `schemas` | 5 | 0 | 0,00 | 0,00 | 1,00 | sim, exceção declarada (ADR 0001) |
| `adapters.gateway` | 1 | 1 | 0,50 | 0,00 | 0,50 | não (fronteira) |
| `adapters.memory_tasks` | 1 | 1 | 0,50 | 0,00 | 0,50 | não (fronteira) |
| `tickets` | 1 | 1 | 0,50 | 0,00 | 0,50 | não (fronteira) |
| `classification`, `extraction`, `report`, `suggestion` | 1 | 2 | 0,67 | 0,00 | 0,33 | não |
| `main` | 0 | 9 | 1,00 | 0,00 | 0,00 | não |

Fonte: [`metrics/results/main.csv`](metrics/results/main.csv).

**Componente que chama o gateway:** [`app/helpdesk/adapters/gateway.py`](app/helpdesk/adapters/gateway.py) (`GatewayTextGenerator`). É o único que importa um cliente de modelo (o SDK `openai`, apontado para o gateway), nenhuma feature o importa, e só o ponto de composição (`app/helpdesk/main.py`) o monta e o entrega às features pelas portas.

### O que mudou entre os três gráficos, e por quê

| | v1-coupled | v2-decoupled | main |
|---|---|---|---|
| Na zona de dor | `config` (1,00), `llm` (0,80), `schemas` (1,00) | `schemas` | `schemas` |
| Abstrações | nenhuma | `ports` (A = 1,00) | `ports` (A = 0,80) |
| Do que as features dependem | `config` + `llm` (concretos e voláteis) | `ports` + `schemas` | `ports` + `schemas` |

- **v1 → v2 (a refatoração):** `config` e `llm` saíram da zona porque **deixaram de existir**, e não porque ganharam um import. O modelo físico, as chaves e o provider foram para o gateway; o resto virou injeção explícita no ponto de composição (plano de refatoração). As features passaram a depender de uma abstração, que ficou sobre a reta.
- **v2 → main (os modos de execução):** `ports` ganhou o que as features novas precisam: `TextStreamer` (a F2 em streaming, separada de quem só quer o texto inteiro), `TaskRunner` (o estado e o executor da F3 assíncrona) e a exceção `ModelUnavailable` (a falha explícita faz parte do contrato). Por isso o Ca dela foi de 6 para 8, e o A caiu de 1,00 para 0,80 com a exceção, que é uma classe concreta. Entrou um adaptador, `adapters.memory_tasks`, na mesma posição de fronteira dos outros adaptadores (ADR 0009, ADR 0010, ADR 0011).
- **O que continua igual:** só `schemas` na zona de dor, como exceção declarada; nenhuma feature nem o componente do gateway entre as exceções. Os adaptadores (`adapters.gateway`, `adapters.memory_tasks`, `tickets`) ficam na fronteira (I = 0,50) por natureza: só o ponto de composição os monta, e cada um depende só da porta que implementa.

## Tabela de capacidades

A aplicação pede uma capacidade lógica ao gateway; o gateway decide o modelo físico, repete o que vale repetir, cai para o equivalente do outro provider e, onde foi decidido, para um modelo fraco ([ADR 0003](docs/adr/0003-capacidades-logicas.md), [ADR 0008](docs/adr/0008-resiliencia-no-gateway.md), [ADR 0009](docs/adr/0009-fallback-com-modelo-fraco.md)). Tudo isso está em [`gateway/config.yaml`](gateway/config.yaml).

| Capacidade | Feature | Modelo primário | Fallback técnico | Política com modelo fraco | Timeout por tentativa | Máximo de tentativas por destino |
|---|---|---|---|---|---|---|
| `ticket-classification` | F1 Classificar ticket | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | cai para `openai/gpt-fake-mini` | 5 s | primário: 2 · fallback técnico: 2 · modelo fraco: 2 |
| `reply-suggestion` | F2 Sugerir resposta | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | cai para `anthropic/claude-fake-mini` | 5 s sem trecho (streaming) | primário: 2 · fallback técnico: 2 · modelo fraco: 2 |
| `topics-report` | F3 Relatório de temas | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | não tem: falha explícita | 20 s (por lote) | primário: 2 · fallback técnico: 2 |
| `order-extraction` | F4 Extrair dados do pedido | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | não tem: falha explícita | 5 s | primário: 2 · fallback técnico: 2 |

O "máximo de tentativas" vale para erro `500` e `429` (1 tentativa + 1 retry, respeitando o `Retry-After`). Em **timeout**, o gateway não repete o mesmo destino: faz 1 tentativa e vai direto ao fallback. Outros erros (`400`, `401`) não são repetidos. A aplicação não repete nada (SDK com `max_retries=0`).

Para conferir (exemplo com a F1):

```bash
scripts/ambiente.sh reset
scripts/ambiente.sh falha openai error_500 gpt-fake-large
scripts/ambiente.sh chamar F1          # status=200
scripts/ambiente.sh calls              # gpt-fake-large 500, gpt-fake-large 500, claude-fake-large 200
scripts/ambiente.sh reset
```

Medido pela borda, com o primário da F1 em cada modo de falha: `error_500` → 200 em ~4 s (2 tentativas no primário); `error_429` → 200 em ~7,5 s (2 tentativas, com o `Retry-After` de 2 s); `timeout` → 200 em ~6 s (1 tentativa de 5 s no primário). O fallback técnico vai para o outro modelo `large`, que dá a mesma saída: a suíte de caracterização continua passando com o primário fora do ar.

## Tabela de fallback

O que cada feature faz quando nenhum modelo `large` responde (os dois em falha), decidido feature por feature pelo que o modelo fraco erra e por quem consome a resposta ([ADR 0009](docs/adr/0009-fallback-com-modelo-fraco.md)):

| Feature | Sem modelo `large` | Status | Corpo | Por quê |
|---|---|---|---|---|
| F1 Classificar ticket | responde com o `gpt-fake-mini` | `200` | o mesmo contrato: `{"ticket_id", "category", "priority"}` | o cliente está esperando; o `mini` classificou igual ao `large` em 40 de 40 tickets |
| F2 Sugerir resposta | responde com o `claude-fake-mini` | `200` | o mesmo stream (`text/event-stream`): trechos `{"chunk": ...}` e `event: end`, com um texto mais curto | o atendente revisa e edita; o `mini` cobre os mesmos pontos, com menos texto |
| F3 Relatório de temas | falha explícita | `202` no pedido; depois a tarefa vai para `failed` | status: `{"state": "failed", "progress": "...", "reason": "Nenhum modelo de IA disponível para gerar o relatório. Peça de novo em instantes."}` | ninguém está esperando; um relatório com lotes de modelos diferentes não avisaria o leitor |
| F4 Extrair dados do pedido | falha explícita | `503` | `{"detail": "Nenhum modelo de IA disponível para atender o pedido agora. Tente novamente em instantes."}` | automação sem revisão humana; o `mini` errou o número do pedido (formato válido) em 4 de 40 tickets e omitiu o produto em 12 |

Se até o modelo fraco falhar, F1 e F2 também respondem `503` com o mesmo corpo. A F2, em streaming, dá o `503` antes de abrir o stream; um erro no meio dele vira `event: error`. A F3, assíncrona, aceita o pedido e a falha aparece no status da tarefa. A comparação entre `large` e `mini` que sustenta a tabela é reproduzível com `python3 scripts/comparar_modelos.py` (cerca de 3 minutos; chama o provider simulado direto). Para conferir o comportamento:

```bash
scripts/ambiente.sh reset
scripts/ambiente.sh falha openai error_500 gpt-fake-large
scripts/ambiente.sh falha anthropic error_500 claude-fake-large
scripts/ambiente.sh chamar F1     # status=200; calls: 2× gpt-fake-large 500, 2× claude-fake-large 500, gpt-fake-mini 200
scripts/ambiente.sh chamar F4     # status=503 {"detail": "Nenhum modelo de IA disponível ..."}; nenhuma chamada a mini
scripts/ambiente.sh calls
scripts/ambiente.sh reset
```

## Fluxos

Como consumir cada feature pela borda (`http://localhost:8000`), no modo decidido no [ADR 0010](docs/adr/0010-modo-de-execucao-por-feature.md).

### F1 Classificar ticket: síncrono

```bash
curl -s -X POST localhost:8000/tickets/classification \
  -H 'Content-Type: application/json' \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","category":"delivery","priority":"high"}
```

- Modo normal: ~1,1–1,2 s (limite: 3 s). Cerca de 1 chamada em 30 leva de ~3,5 a ~4,7 s: o provider simulado segura a resposta de inferência por ~2,4 a ~3,6 s mais ou menos a cada 30 s, fora do `duration_ms` que ele mesmo registra. A pausa aparece igual chamando o provider direto, sem gateway nem aplicação, inclusive pelo IP; não aparece no `/health` de nenhum serviço. Como `provider-fake/` não pode ser alterado e um timeout agressivo só trocaria a pausa por chamadas pagas em dobro, a cauda foi aceita ([ADR 0010](docs/adr/0010-modo-de-execucao-por-feature.md)).
- Primário travado: ~6 s pelo fallback técnico. Os dois `large` travados: ~11 s pelo modelo fraco.
- Sem nenhum modelo, ou com o gateway sem responder: `503` `{"detail": "Nenhum modelo de IA disponível para atender o pedido agora. Tente novamente em instantes."}` em até ~13 s. A aplicação dá no máximo 12 s ao gateway em F1 e F4; borda, rede e requisição somam ~1 s.

### F2 Sugerir resposta: streaming (Server-Sent Events)

```bash
curl -N -X POST localhost:8000/tickets/reply-suggestion \
  -H 'Content-Type: application/json' \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

Resposta: `200`, `Content-Type: text/event-stream`, com o texto chegando em trechos e um evento de fim:

```
data: {"chunk": "Olá! Sinto"}
data: {"chunk": " muito pelo"}
...
event: end
data: {"ticket_id": "TK-00042"}
```

- Primeiro trecho pela borda em ~0,9 s (limite: 1,5 s); o texto completo em ~16 s, chegando aos poucos (~600 trechos).
- **Erro no meio do stream** (o `200` já foi enviado): o stream termina com `event: error` e `data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}`. O texto que já chegou fica com o atendente; não há fallback no meio, porque recomeçar com outro modelo duplicaria o texto. Para provocar: `scripts/ambiente.sh falha anthropic midstream_error claude-fake-large`.
- **Primário travado:** o gateway espera no máximo 5 s pelo próximo trecho e cai para o fallback técnico; primeiro trecho em ~6 s.
- **Sem modelo `large`:** o texto vem do `claude-fake-mini` (mais curto), no mesmo formato.
- **Sem modelo nenhum:** a falha acontece antes do primeiro trecho, quando o status ainda não saiu: `503` `{"detail": "Nenhum modelo de IA disponível para atender o pedido agora. Tente novamente em instantes."}`, como em F1 e F4.
- Para ver o tempo do primeiro trecho: `curl -sN -o /dev/null -w '%{time_starttransfer}s até o 1º byte, %{time_total}s no total\n' ...` (mesmos parâmetros).

### F3 Relatório de temas: assíncrono (Asynchronous Request-Reply)

O pedido é aceito na hora; o relatório é processado fora da requisição e buscado depois. O painel consulta a URL de status no ritmo do `Retry-After` (não há callback).

```bash
# 1. Pedir o relatório do mês
curl -s -i -X POST localhost:8000/reports/topics \
  -H 'Content-Type: application/json' \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
# HTTP/1.1 202 Accepted
# location: /reports/topics/status/778549a1cd5f
# retry-after: 5

# 2. Consultar o status (repetir a cada Retry-After segundos)
curl -s -i localhost:8000/reports/topics/status/778549a1cd5f
# enquanto roda:   200 {"state": "running", "progress": "2400/5000"}
# quando termina:  303 See Other, location: /reports/topics/778549a1cd5f
# se falhar:       200 {"state": "failed", "progress": "0/5000", "reason": "Nenhum modelo de IA disponível para gerar o relatório. Peça de novo em instantes."}

# 3. Buscar o resultado
curl -s localhost:8000/reports/topics/778549a1cd5f
# 200 {"start": "2026-08-01", "end": "2026-08-31", "total_tickets": 5000, "topics": [...]}
```

- O `POST` responde em ~20 ms (limite: 1 s). O mês (5.000 tickets, 34 lotes de 150) fica pronto em ~1,5 min: até 4 lotes rodam ao mesmo tempo, e o resultado é agregado na ordem dos lotes, então o mesmo período dá sempre o mesmo relatório ([ADR 0011](docs/adr/0011-estado-e-execucao-da-f3.md)).
- Erros de entrada continuam síncronos: período invertido ou data inválida → `422` na hora. Id desconhecido → `404` no status e no resultado.
- Sem nenhum `large` (a F3 não tem modelo fraco) ou com os dois providers fora: a tarefa vai para `failed` com o motivo; medido em ~11 s com os dois providers inteiros em `error_500`. Uma tarefa nunca fica presa em `running`: cada chamada tem prazo de 25 s na aplicação, e qualquer erro encerra a tarefa.
- As tarefas vivem na memória da aplicação: um reinício do serviço `app` perde as que estavam em andamento (fora de escopo, enunciado, "Fora de escopo"). Pedidos iguais criam tarefas diferentes (deduplicar também é fora de escopo).

### F4 Extrair dados do pedido: síncrono

```bash
curl -s -X POST localhost:8000/tickets/extraction \
  -H 'Content-Type: application/json' \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
# 200 {"ticket_id":"TK-00042","order_number":"#481516","product":null}
```

- Modo normal: ~1,2 s. Primário travado: ~6 s pelo fallback técnico.
- Sem nenhum `large`: `503` com o mesmo corpo da F1, sem chamar modelo fraco (ADR 0009); com os dois `large` travados, em ~11–13 s.
- Quem consome a F4 (a automação de troca) trata o `503` como "reprocessar depois".

Para medir o tempo pela borda: acrescente `-o /dev/null -w '%{http_code} %{time_total}s\n'` ao `curl`.

## Troca de modelo

A aplicação só conhece o nome lógico de cada capacidade ([ADR 0003](docs/adr/0003-capacidades-logicas.md)); o modelo físico está só na configuração do gateway.

1. **Arquivo:** [`gateway/config.yaml`](gateway/config.yaml).
2. **O que alterar:** no bloco da capacidade (`model_name`), a linha `model:` de `litellm_params`. Exemplo, a classificação passando para o modelo pequeno do mesmo provider:

   ```yaml
     - model_name: ticket-classification
       litellm_params:
         model: openai/gpt-fake-mini        # antes: openai/gpt-fake-large
         api_base: http://provider-fake:8090/openai/v1
         api_key: os.environ/FAKE_OPENAI_KEY
   ```

   Para mudar também de provider, troque juntas as três linhas: `model` (`anthropic/claude-fake-...`), `api_base` (`http://provider-fake:8090/anthropic`) e `api_key` (`os.environ/FAKE_ANTHROPIC_KEY`).
3. **Comando:** reiniciar só o gateway.

   ```bash
   docker compose restart gateway
   ```

Para conferir:

```bash
docker inspect -f '{{.State.StartedAt}}' $(docker compose ps -q app)   # anote antes da troca
curl -s -X POST localhost:8090/admin/reset
scripts/ambiente.sh chamar F1
curl -s "localhost:8090/admin/calls?last=1"                            # "model": "gpt-fake-mini"
docker inspect -f '{{.State.StartedAt}}' $(docker compose ps -q app)   # igual: o app não foi reiniciado nem reconstruído
```

O que saber antes de trocar:

- **Janela durante o reinício.** Enquanto o gateway reinicia, as features síncronas respondem `503` pela borda, com o corpo da falha explícita (`{"detail": "Nenhum modelo de IA disponível ..."}`), até o gateway voltar: medido em quatro trocas, de 7 a 8 respostas `503` em 7,6 a 8,6 s. A F2 também responde `503` antes de abrir o stream, e um relatório da F3 em andamento pode terminar em `failed` se um lote cair nessa janela. Faça a troca fora do horário de pico ou aceite essa janela.
- **Trocar por configuração não é trocar sem consequência.** Com `order-extraction` apontando para `gpt-fake-mini`, a suíte de caracterização reprova no ticket que tem uma nota fiscal antes do pedido: o `mini` devolve o número da nota no lugar do pedido, e a resposta continua com formato válido. A troca é barata de fazer; a qualidade de cada modelo em cada tarefa precisa ser conferida antes (a suíte e o `/admin/calls` são o jeito de fazer isso).

## Roteiro de governança

As chaves virtuais do gateway nascem na subida, sem passo manual: o serviço `gateway-init` roda uma vez, cria as que faltam com os valores fixos do `.env` e reaplica os limites declarados em [`gateway/init_keys.py`](gateway/init_keys.py) ([ADR 0004](docs/adr/0004-governanca-chaves-orcamento-e-limite.md), [ADR 0006](docs/adr/0006-inicializador-de-chaves.md)). O banco do gateway guarda as chaves e o gasto ([ADR 0005](docs/adr/0005-banco-do-gateway.md)).

| Chave (`.env`) | Para quê | Orçamento | Limite de requisições | Capacidades |
|---|---|---|---|---|
| `HELPDESK_GATEWAY_KEY` | a aplicação (único uso) | US$ 50 a cada 30 dias ([ADR 0007](docs/adr/0007-teto-de-gasto-com-ia.md)) | 600 por minuto | as 4 |
| `GOVERNANCE_BUDGET_KEY` | demonstrar a recusa por orçamento | US$ 0,0001 (menos que uma classificação, ~US$ 0,00015) | — | `ticket-classification` |
| `GOVERNANCE_RPM_KEY` | demonstrar a recusa por limite | — | 2 por minuto | `ticket-classification` |

O gateway não é publicado no host; `scripts/ambiente.sh gateway CHAVE` faz a chamada de dentro do container `app` e mostra o status e a resposta (ou a mensagem de erro do gateway). Com o ambiente no ar:

```bash
scripts/ambiente.sh reset                                   # /admin/calls vazio
scripts/ambiente.sh calls                                   # (0 registro)

# Orçamento: a 1ª passa (o gasto ainda é 0), a 2ª é recusada
scripts/ambiente.sh gateway sk-roteiro-orcamento-0001       # status=200 {"category": ...}
scripts/ambiente.sh calls                                   # (1 registro)
scripts/ambiente.sh gateway sk-roteiro-orcamento-0001       # status=429 Budget has been exceeded! ... Current cost: 0.0001475, Max budget: 0.0001
scripts/ambiente.sh calls                                   # continua (1 registro): a recusa não chegou ao provider

# Limite de requisições: 2 por minuto
scripts/ambiente.sh gateway sk-roteiro-limite-0001          # status=200
scripts/ambiente.sh gateway sk-roteiro-limite-0001          # status=200
scripts/ambiente.sh calls                                   # (3 registros)
scripts/ambiente.sh gateway sk-roteiro-limite-0001          # status=429 Rate limit exceeded for api_key ...
scripts/ambiente.sh calls                                   # continua (3 registros)

# O helpdesk continua funcionando com a chave dele
scripts/ambiente.sh chamar F1                               # status=200
```

O que observar:

- **As duas recusas são `429` do gateway e não aumentam o `/admin/calls`:** a requisição para antes de chegar ao provider.
- **O orçamento é conferido antes da chamada, contra o gasto acumulado até ali.** A primeira requisição passa com gasto 0 e custa mais que o orçamento inteiro; só a seguinte é recusada. Um orçamento pode ser ultrapassado em até uma chamada: é um "pare de aceitar", não uma reserva de saldo.
- **O gasto da chave de orçamento não volta a zero** (ela não tem período), nem com `/admin/reset` (que só limpa o provider) nem reiniciando o gateway: depois da primeira execução do roteiro, ela já começa recusando. Para repetir a sequência completa, suba do zero: `docker compose down -v && docker compose up -d --build --wait`.
- O limite de requisições vale por janela de 1 minuto; espere um minuto para a chave voltar a aceitar.
- O preço de cada modelo está declarado em `gateway/config.yaml` (`input_cost_per_token`, `output_cost_per_token`, da tabela do provider simulado). Sem ele, o gateway calcularia custo zero e nenhum orçamento estouraria.

## Mapa de decisões

Cada decisão está num ADR em [`docs/adr/`](docs/adr/), com contexto, opções, decisão, consequências e o comando que prova o comportamento. Níveis: **corporativa** decide qual problema a empresa resolve e com que limites; **solução** decide como o sistema resolve; **software** decide como cada peça é construída.

| ADR | Nível | Decisão em uma linha |
|---|---|---|
| [0001](docs/adr/0001-leitura-da-metrica.md) | software | Medir o acoplamento com a régua fixa (D com I e A arredondados) e declarar `schemas` como única exceção estável por natureza |
| [0002](docs/adr/0002-gateway-litellm-na-frente-dos-providers.md) | solução | LiteLLM Proxy como AI Gateway, atrás da aplicação e na frente dos providers; chaves dos providers só nele |
| [0003](docs/adr/0003-capacidades-logicas.md) | solução | Uma capacidade lógica por feature, nomeada pelo propósito, e não pelo modelo |
| [0004](docs/adr/0004-governanca-chaves-orcamento-e-limite.md) | solução | Chaves virtuais por finalidade (aplicação, roteiro de orçamento, roteiro de limite); recusa antes do provider |
| [0005](docs/adr/0005-banco-do-gateway.md) | software | Postgres (`gateway-db`) para as chaves virtuais, o orçamento e o gasto do gateway |
| [0006](docs/adr/0006-inicializador-de-chaves.md) | software | Serviço `gateway-init` cria e atualiza as chaves na subida, sem passo manual |
| [0007](docs/adr/0007-teto-de-gasto-com-ia.md) | corporativa | Teto de US$ 50 a cada 30 dias e 600 requisições por minuto para o gasto com IA do helpdesk |
| [0008](docs/adr/0008-resiliencia-no-gateway.md) | solução | Timeout, retry (2 tentativas em erro, 1 em timeout) e fallback técnico para o outro provider, todos no gateway |
| [0009](docs/adr/0009-fallback-com-modelo-fraco.md) | solução | Sem nenhum `large`: F1 e F2 caem para o `mini`; F3 e F4 falham explicitamente |
| [0010](docs/adr/0010-modo-de-execucao-por-feature.md) | solução | F1 e F4 síncronas, F2 em streaming (SSE), F3 assíncrona (Request-Reply com consulta de status) |
| [0011](docs/adr/0011-estado-e-execucao-da-f3.md) | software | Tarefas da F3 em memória na aplicação; lotes 4 em paralelo, agregados na ordem |
