# Plano de refatoração: da v1-coupled à v2-decoupled

- Data: 2026-12-01
- Ponto de partida: tag `v1-coupled` (`a37da00`), medida em [`metrics/results/v1-coupled.csv`](../metrics/results/v1-coupled.csv)
- Régua e exceções da métrica: [ADR 0001](adr/0001-leitura-da-metrica.md)

## Ponto de partida

| Componente | Ca | Ce | I | A | D | Situação |
|---|---|---|---|---|---|---|
| `config` | 6 | 0 | 0,00 | 0,00 | 1,00 | zona de dor |
| `schemas` | 5 | 0 | 0,00 | 0,00 | 1,00 | zona de dor, exceção declarada (ADR 0001) |
| `llm` | 4 | 1 | 0,20 | 0,00 | 0,80 | zona de dor |
| `tickets` | 1 | 1 | 0,50 | 0,00 | 0,50 | fronteira da zona |
| `classification`, `extraction`, `suggestion` | 1 | 3 | 0,75 | 0,00 | 0,25 | perto da reta |
| `report` | 1 | 4 | 0,80 | 0,00 | 0,20 | perto da reta |
| `main` | 0 | 5 | 1,00 | 0,00 | 0,00 | sobre a reta |

D médio da v1: 0,47. Nenhuma classe abstrata em toda a aplicação.

O que a métrica mostra, junto com o diagnóstico do README: todas as features dependem de dois módulos concretos que guardam os detalhes mais voláteis do sistema. `llm` conhece os dois SDKs, os endereços e o formato de cada API; `config` conhece as chaves dos providers e o modelo físico de cada feature. Trocar um modelo exige mudar código e reconstruir a aplicação (Dor 4), e não há nenhum contrato entre as features e quem fala com os modelos.

## Componentes-alvo

1. **`llm`**: alvo principal. Está na zona de dor e é o componente que vai falar com o gateway, por isso não pode ser exceção (EXERCICIO.md:213, 385).
2. **`config`**: está na zona de dor e concentra o que mais muda (provider, modelo, chaves). Não é estável por natureza.
3. **Features** (`classification`, `extraction`, `suggestion`, `report`): não estão na zona, mas mudam de dependência: deixam de importar `llm` e `config` e passam a depender de uma porta.
4. **`main`**: passa a ser o ponto de composição da aplicação.

Fora dos alvos:

- **`schemas`**: exceção declarada no ADR 0001 (tipos de valor do contrato HTTP). Não muda.
- **`tickets`**: ponto de atenção, não alvo. Está na fronteira (I = 0,50, D = 0,50), e a eliminação de `config` pode empurrá-lo para dentro da zona (ver Riscos).

## Estratégia por componente

### `llm` → porta + adaptador (inverter a dependência, aumentar A)

- Criar uma **porta**: um `typing.Protocol` com a operação que as features precisam ("completar uma tarefa com uma capacidade lógica e devolver o texto"). As features passam a depender dessa abstração, e não de um SDK.
- Criar um **adaptador do gateway**, concreto, que implementa a porta chamando o gateway com o nome lógico e a chave do gateway. É o **único** componente de `app/` que conhece o cliente do gateway (EXERCICIO.md:386). Usa o SDK `openai` com `max_retries=0` e timeout explícito: retry e fallback ficam só no gateway (ver Revisão 1).
- `llm` deixa de existir quando a última feature migrar (Etapa 9). Até lá, convive com a porta.
- Efeito esperado: porta com A = 1, I = 0, D = 0 (abstrata e estável, como deve ser quem tem muitos dependentes). O adaptador não pode cair na zona.

### `config` → eliminar e injetar (inverter a dependência, compor)

- O ponto de composição (`main.py`) lê o ambiente (URL e chave do gateway, caminho do arquivo de tickets) e entrega esses valores por construtor ou parâmetro a quem precisa: o adaptador e a leitura de tickets.
- Cada constante vai para quem a usa: o tamanho do lote (`TICKETS_PER_CALL`) para `report`; o limite de tokens de saída para o adaptador.
- Os nomes de modelo físico e as chaves dos providers saem de `app/` e vão para o gateway (EXERCICIO.md:237-238). Cada feature conhece só o **nome lógico** da sua capacidade, que é parte do que ela é. Os nomes são definidos na Etapa 7.
- Efeito esperado: `config` some do gráfico; ninguém mais depende de um módulo de configuração concreto.

### Features → dependem da porta (inverter a dependência)

- Cada feature recebe a porta já montada, em vez de importar `llm` e `config`.
- As regras de negócio ficam onde estão (valores permitidos da F1, formato do pedido da F4, lotes e agregação da F3).
- Efeito esperado: Ce troca `config` + `llm` por `ports`; continuam perto da reta.

### `main` → ponto de composição (compor)

- Monta o adaptador do gateway com os valores do ambiente e o entrega às features (pela injeção de dependências do FastAPI ou na criação dos objetos).
- É o único componente, além do próprio adaptador, que importa o adaptador.
- Efeito esperado: I = 1, D = 0. É natural que o ponto de composição dependa de tudo.

## Critério de pronto

A `v2-decoupled` está pronta quando, ao mesmo tempo:

1. **Métrica:** `python metrics/coupling.py app/helpdesk --name v2-decoupled` não mostra nenhum componente na zona de dor (A < 0,5, I < 0,5 e D ≥ 0,5), exceto `schemas` (ADR 0001). O adaptador do gateway e as features não podem estar na zona.
2. **Comportamento:** `pytest tests/characterization -q` passa com o compose no ar, e `git diff v1-coupled -- tests/characterization` está vazio (a suíte não foi alterada).
3. **Componente único:** o código que chama o gateway mora em um só componente; nenhuma feature o importa, só `main` (EXERCICIO.md:386).
4. **Gateway de fato:** `grep -rE "gpt-fake|claude-fake" app/` e `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retornam nada, e depois de `/admin/reset` cada feature gera no `/admin/calls` só modelos `large` (EXERCICIO.md:226-227).

Os quatro itens são verificáveis por comando. A métrica não decide sozinha: um componente que sai da zona só porque ganhou um import sem função não conta (EXERCICIO.md:526).

## Piloto

**Componente:** `classification` (F1), escolhido porque:

- percorre o caminho inteiro da nova arquitetura (porta, adaptador do gateway, composição em `main`) numa feature curta e síncrona;
- exercita o parse do JSON e a validação dos valores permitidos, que precisam continuar iguais;
- a suíte tem 5 casos da F1 (2 de sucesso e 3 de erro de entrada) para pegar regressão;
- `llm` continua servindo as outras três features, então o piloto mostra a convivência das duas formas antes de escalar.

### Medição antes do piloto

`python metrics/coupling.py app/helpdesk --name antes-do-piloto --out .testes/metrica`, em 2026-12-01, com o gateway já no compose e `app/` ainda idêntico à `v1-coupled` (o CSV é igual a `metrics/results/v1-coupled.csv`):

| Componente | Ca | Ce | I | A | D | Zona de dor |
|---|---|---|---|---|---|---|
| `classification` | 1 | 3 | 0,75 | 0,00 | 0,25 | não |
| `config` | 6 | 0 | 0,00 | 0,00 | 1,00 | sim |
| `extraction` | 1 | 3 | 0,75 | 0,00 | 0,25 | não |
| `llm` | 4 | 1 | 0,20 | 0,00 | 0,80 | sim |
| `main` | 0 | 5 | 1,00 | 0,00 | 0,00 | não |
| `report` | 1 | 4 | 0,80 | 0,00 | 0,20 | não |
| `schemas` | 5 | 0 | 0,00 | 0,00 | 1,00 | sim (exceção, ADR 0001) |
| `suggestion` | 1 | 3 | 0,75 | 0,00 | 0,25 | não |
| `tickets` | 1 | 1 | 0,50 | 0,00 | 0,50 | não (fronteira) |

### O que o piloto fez

- `ports.py`: a porta `TextGenerator` (`typing.Protocol`) com `complete(capability, task, content) -> str`.
- `adapters/gateway.py`: `GatewayTextGenerator`, que implementa a porta com o SDK `openai` apontado para o gateway (`max_retries=0`, timeout explícito), passando o nome lógico no campo `model`.
- `classification.py`: recebe a porta e usa a capacidade `ticket-classification`; não importa mais `llm` nem `config`.
- `main.py`: monta o adaptador com `GATEWAY_URL` e `GATEWAY_API_KEY` e o entrega à F1.
- As outras três features continuam em `llm`/`config`, chamando o provider direto.

Comportamento: suíte de caracterização sem alteração, 15 passed. Depois de `/admin/reset`, a F1 pela borda gera no log do gateway uma requisição a mais e, no `/admin/calls`, `openai`/`gpt-fake-large`/`classify`. Com o `gpt-fake-large` em `error_500`, a F1 faz 3 tentativas no provider (as do gateway) e responde `500` em 5,2 s.

### Medição depois do piloto

`python metrics/coupling.py app/helpdesk --name depois-do-piloto --out .testes/metrica`, em 2026-12-01:

| Componente | Ca | Ce | I | A | D | Zona de dor | Antes (D) |
|---|---|---|---|---|---|---|---|
| `adapters.gateway` | 1 | 1 | 0,50 | 0,00 | 0,50 | não (fronteira) | — |
| `classification` | 1 | 2 | 0,67 | 0,00 | 0,33 | não | 0,25 |
| `config` | 5 | 0 | 0,00 | 0,00 | 1,00 | sim | 1,00 |
| `extraction` | 1 | 3 | 0,75 | 0,00 | 0,25 | não | 0,25 |
| `llm` | 3 | 1 | 0,25 | 0,00 | 0,75 | sim | 0,80 |
| `main` | 0 | 6 | 1,00 | 0,00 | 0,00 | não | 0,00 |
| `ports` | 2 | 0 | 0,00 | 1,00 | 0,00 | não | — |
| `report` | 1 | 4 | 0,80 | 0,00 | 0,20 | não | 0,20 |
| `schemas` | 5 | 0 | 0,00 | 0,00 | 1,00 | sim (exceção, ADR 0001) | 1,00 |
| `suggestion` | 1 | 3 | 0,75 | 0,00 | 0,25 | não | 0,25 |
| `tickets` | 1 | 1 | 0,50 | 0,00 | 0,50 | não (fronteira) | 0,50 |

Leitura:

- `ports` nasce sobre a reta (A = 1, I = 0, D = 0): abstrata e estável, como deve ser o componente de que as features dependem.
- `llm` e `config` perderam um dependente cada, mas continuam na zona: só saem quando as outras três features migrarem (Etapa 9).
- O D de `classification` **piorou** de 0,25 para 0,33, embora a dependência tenha melhorado: ela trocou dois módulos concretos e voláteis (`config`, `llm`) por uma abstração (`ports`). Com Ce menor, I caiu de 0,75 para 0,67 e o ponto se afastou um pouco da reta.
- O adaptador ficou exatamente na fronteira (I = 0,50, D = 0,50), pelo motivo previsto nos riscos: só `main` o importa (Ca = 1) e ele só depende da porta que implementa (Ce = 1).

## Riscos e pontos de atenção

- **O adaptador do gateway pode cair na zona por acidente.** Se ele não importar nenhum componente e só `main` o importar, fica Ce = 0, Ca = 1, I = 0, D = 1. Declarar explicitamente a porta que ele implementa (herdar da porta) é design legítimo, porque documenta o contrato. Acrescentar um import sem função para mexer no número não é (EXERCICIO.md:526).
- **`tickets` pode entrar na zona.** Ao receber o caminho do arquivo injetado, deixa de importar `config` e vira folha concreta (Ce = 0, Ca = 1 → D = 1). Opções a avaliar com o número na mão depois do piloto: tratá-lo como adaptador de leitura atrás de uma porta (`report` depende da porta) ou outra estrutura que se justifique pelo design, e não pela fórmula.
- **Retries multiplicados.** Se o adaptador usar um SDK para falar com o gateway, o SDK traz retries próprios, que se somam aos do gateway (EXERCICIO.md:246). Ver na Etapa 8, com um provider em `error_500` e o `/admin/calls`.
- **Saídas da suíte.** Por trás de cada capacidade fica um `large`; um `mini` muda as saídas que a suíte fixou (EXERCICIO.md:227).

## Revisões

Registro do que mudou neste plano e por quê, com base no piloto e nas medições.

### Revisão 1 — o adaptador não faz retry e tem timeout explícito (2026-12-01, piloto)

- **Plano original:** "como ele chama o gateway (SDK ou cliente HTTP) é decisão da Etapa 8", sem nada sobre retry e timeout.
- **O que o piloto mostrou:** com o `gpt-fake-large` em `error_500`, chamando a capacidade pelo gateway, o gateway sozinho faz 3 tentativas no provider. Pelo SDK `openai` com o padrão (`max_retries=2`), foram **9** tentativas (3 × 3) e 14,6 s até falhar; com `max_retries=0`, 3 tentativas em 4,7 s; por HTTP direto, 3 tentativas em 5,1 s.
- **Mudança:** a estratégia de `llm` passa a dizer que o adaptador usa o SDK `openai` (escolha do usuário) com `max_retries=0` e timeout explícito (25 s por enquanto, abaixo dos 30 s da borda). Retry e fallback moram só no gateway, onde são configurados e declarados (Etapa 12). Todo adaptador futuro segue a mesma regra.

### Revisão 2 — o critério de pronto é a zona, não o D de cada componente (2026-12-01, piloto)

- **Plano original:** para as features, "efeito esperado: continuam perto da reta".
- **O que o piloto mostrou:** o D de `classification` subiu de 0,25 para 0,33 com uma dependência melhor (abstração no lugar de dois concretos voláteis). Se o critério fosse "D de cada componente não piora", o piloto seria rejeitado por uma melhora real.
- **Mudança:** o critério de pronto continua sendo o da seção acima (zona de dor vazia, exceto `schemas`), e fica explícito que variações de D fora da zona não são critério de aceite ou rejeição; elas são lidas junto com o que mudou nas dependências.

### Revisão 3 — o adaptador e `tickets` ficam na fronteira por natureza (2026-12-01, piloto)

- **Plano original:** risco de o adaptador cair na zona por acidente; a sugestão era declarar a porta que ele implementa.
- **O que o piloto mostrou:** declarando a porta, o adaptador fica em I = 0,50, D = 0,50, exatamente na fronteira (fora da zona porque I não é < 0,5). É a forma natural de um adaptador que só `main` monta: Ca = 1 (o ponto de composição) e Ce = 1 (a porta). `tickets` está na mesma posição hoje.
- **Mudança:** a fronteira é o estado esperado para o adaptador e para `tickets` (quando virar adaptador de leitura atrás de uma porta, na Etapa 9). Não vamos buscar um D menor com imports sem função (EXERCICIO.md:526). Se a eliminação de `config` levar `tickets` para dentro da zona, a saída é a porta de leitura, que o deixa na mesma posição do adaptador do gateway.

## Handoff para o agente

A preencher na Etapa 9: o que foi entregue ao agente (este plano, o critério de pronto, os comandos da suíte e da métrica, as restrições e o que ele não pode tocar), como cada passo foi aceito ou rejeitado pela suíte e pela métrica, e os casos de rejeição ou correção.
