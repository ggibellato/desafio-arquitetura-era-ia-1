# 0001. Medir o acoplamento com a régua fixa e ler a zona de dor com critério

- Status: aceita
- Data: 2026-12-01
- Nível: software

## Contexto

A refatoração da `v1-coupled` precisa de um critério de pronto observável, e não de opinião (enunciado, requisito 3). A métrica é a Main Sequence, com a régua fixa do requisito 3 (enunciado, requisito 3), aplicada igual nas três medições (`v1-coupled`, `v2-decoupled`, `main`). A régua deixa alguns detalhes de implementação em aberto, e a fórmula coloca na zona de dor qualquer módulo concreto sem dependências que seja importado por alguém (I = 0, A = 0 → D = 1), inclusive tipos de valor que quase nunca mudam (enunciado, requisito 3).

Medição da `v1-coupled` (`metrics/results/v1-coupled.csv`): `config` (Ca 6, D 1,00), `schemas` (Ca 5, D 1,00) e `llm` (Ca 4, Ce 1, D 0,80) estão na zona de dor; nenhum módulo tem classe abstrata.

## Opções consideradas

Arredondamento de D:

1. D calculado com I e A crus e arredondado no fim.
2. D calculado com I e A já arredondados para 2 casas.

Componentes concretos e estáveis na zona de dor (`schemas`):

1. Declarar como estável por natureza, com justificativa.
2. Reduzir o Ca de `schemas` (só a camada HTTP o importa): continua I = 0 e D = 1, não sai da zona.
3. Fazer `schemas` importar algo ou transformar os modelos em `Protocol` para mexer em I ou A: é desenhar o código pela fórmula (enunciado, "Dicas finais").

## Decisão

**Arredondamento:** opção 2. I e A são arredondados para 2 casas e D = |A + I − 1| é calculado com esses valores, de modo que o CSV é internamente consistente (qualquer um confere D a partir das colunas I e A). O arredondamento é "metade para cima" (0,125 → 0,13), feito com `fractions.Fraction`; o `round()` do Python daria 0,12 por causa da representação em ponto flutuante. Na `v1-coupled` as duas opções dão os mesmos números (A = 0 em todos e todo I é exato em 2 casas).

**Detalhes da régua no script (`metrics/coupling.py`):**

- O código é lido com `ast`, nunca importado.
- Contam imports em qualquer lugar do módulo (inclusive dentro de funções).
- `from . import config, llm` conta duas dependências (cada nome que é um componente); `from .schemas import A, B` conta uma (`schemas`).
- Import absoluto conta quando começa pelo nome da pasta medida (`from helpdesk import config`, `import helpdesk.schemas`).
- Import de um pacote (`__init__.py`) não conta, porque `__init__.py` não é componente pela régua.
- Classe abstrata é a que tem `Protocol`/`typing.Protocol` (inclusive `Protocol[T]`) ou `ABC`/`abc.ABC` entre as bases diretas; contam todas as classes definidas no módulo.
- Componentes em ordem alfabética, valores com 2 casas fixas; o PNG é gravado sem metadados de versão, então rodar de novo reproduz os dois arquivos byte a byte.

**Exceções (estáveis por natureza):** opção 1, só para `schemas`.

| Componente | Por que está na zona | Por que é estável por natureza |
|---|---|---|
| `schemas` | Ce = 0, Ca = 5, só classes concretas → I = 0, A = 0, D = 1 | São os tipos de valor do contrato HTTP (entrada e saída das 4 rotas, modelos pydantic sem lógica). Só mudam se o contrato externo mudar, e o contrato é fixado pela suíte de caracterização, que é idêntica entre `v1-coupled` e `v2-decoupled`. Nenhum detalhe volátil (provider, modelo, credencial, SDK) mora nele. |

Não são exceção, e precisam sair da zona pela refatoração:

- `llm`: é o componente que fala com os modelos e, na `v2`, vai chamar o gateway; o enunciado proíbe declará-lo (enunciado, requisito 3 e "Critérios de Aceite").
- `config`: carrega provider e modelo de cada feature, o detalhe mais volátil do sistema (Dor 4 do diagnóstico). Está na zona porque é concreto e todos dependem dele, e isso é exatamente o problema.

A exceção vale enquanto `schemas` continuar só com tipos de valor. Se ganhar lógica ou detalhe de infraestrutura, deixa de ser estável por natureza e esta decisão precisa ser revista.

## Consequências

- A comparação entre as três medições é válida porque o script e a régua são os mesmos; mudar o script exige medir de novo as três versões.
- A métrica aponta onde olhar; a refatoração é aceita pelo que melhora na estrutura, não só pelo número.

## Leitura das três medições

| | v1-coupled | v2-decoupled | main |
|---|---|---|---|
| Na zona de dor | `config`, `llm`, `schemas` | `schemas` | `schemas` |
| Exceções declaradas | `schemas` | `schemas` | `schemas` |

- A exceção continua sendo só `schemas`, e ele continua só com tipos de valor do contrato HTTP. Na `main`, a F2 deixou de usar o tipo da sugestão síncrona, que foi removido: `schemas` ficou menor, não ganhou lógica.
- `config` e `llm` saíram da zona por eliminação (v2), e não por um import acrescentado (enunciado, "Dicas finais").
- Os adaptadores (`adapters.gateway`, `adapters.memory_tasks`, `tickets`) ficam na fronteira (I = 0,50, D = 0,50): o ponto de composição os monta, e cada um depende só da porta que implementa. Não são exceção, porque não estão na zona.
- O script e a régua são os mesmos nas três medições: rodar o script da `main` sobre um checkout da `v1-coupled` reproduz o `v1-coupled.csv` byte a byte.

## Evidência

```bash
python metrics/coupling.py app/helpdesk --name main          # a main
git worktree add ../v1 v1-coupled
python metrics/coupling.py ../v1/app/helpdesk --name v1-coupled
git diff --exit-code metrics/results/v1-coupled.csv
```
