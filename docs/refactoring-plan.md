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
- Criar um **adaptador do gateway**, concreto, que implementa a porta chamando o gateway com o nome lógico e a chave do gateway. É o **único** componente de `app/` que conhece o cliente do gateway (EXERCICIO.md:386). Como ele chama o gateway (SDK ou cliente HTTP) é decisão da Etapa 8.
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

A preencher na Etapa 8 (rodar o script sobre `app/helpdesk` imediatamente antes de mexer).

### Medição depois do piloto

A preencher na Etapa 8.

## Riscos e pontos de atenção

- **O adaptador do gateway pode cair na zona por acidente.** Se ele não importar nenhum componente e só `main` o importar, fica Ce = 0, Ca = 1, I = 0, D = 1. Declarar explicitamente a porta que ele implementa (herdar da porta) é design legítimo, porque documenta o contrato. Acrescentar um import sem função para mexer no número não é (EXERCICIO.md:526).
- **`tickets` pode entrar na zona.** Ao receber o caminho do arquivo injetado, deixa de importar `config` e vira folha concreta (Ce = 0, Ca = 1 → D = 1). Opções a avaliar com o número na mão depois do piloto: tratá-lo como adaptador de leitura atrás de uma porta (`report` depende da porta) ou outra estrutura que se justifique pelo design, e não pela fórmula.
- **Retries multiplicados.** Se o adaptador usar um SDK para falar com o gateway, o SDK traz retries próprios, que se somam aos do gateway (EXERCICIO.md:246). Ver na Etapa 8, com um provider em `error_500` e o `/admin/calls`.
- **Saídas da suíte.** Por trás de cada capacidade fica um `large`; um `mini` muda as saídas que a suíte fixou (EXERCICIO.md:227).

## Revisões

Registro do que mudou neste plano e por quê, com base no piloto e nas medições. A primeira revisão entra na Etapa 8.

## Handoff para o agente

A preencher na Etapa 9: o que foi entregue ao agente (este plano, o critério de pronto, os comandos da suíte e da métrica, as restrições e o que ele não pode tocar), como cada passo foi aceito ou rejeitado pela suíte e pela métrica, e os casos de rejeição ou correção.
