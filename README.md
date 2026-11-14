# Ebinex SDK

Scaffold de uma biblioteca Python assíncrona para a Ebinex.

**Estado atual:** o pacote, os contratos de domínio e a estrutura de desenvolvimento
estão preparados. Login, consultas, streaming e envio de ordens ainda dependem de
implementação e validação contra a corretora. Esses métodos levantam
`FeatureNotImplementedError`; não retornam dados inventados nem executam operações.

## Desenvolvimento

Requer Python 3.11+ e [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
uv run python examples/inspect_scaffold.py
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run python -m build
```

`uv sync` cria o ambiente `.venv` e instala o pacote local e as dependências de
desenvolvimento. O arquivo `uv.lock` fixa a resolução usada no projeto.

Para instalar somente a biblioteca a partir desta pasta:

```powershell
py -m pip install .
```

## Contrato público inicial

```python
from decimal import Decimal

from ebinex_sdk import (
    AccountEnvironment,
    ClientConfig,
    Credentials,
    Direction,
    EbinexClient,
    OrderRequest,
)

client = EbinexClient(
    credentials=Credentials(email="seu-email@example.com", password="sua-senha"),
    config=ClientConfig(environment=AccountEnvironment.TEST),
)

request = OrderRequest(
    symbol="IDXUSDT",
    direction=Direction.CALL,
    investment=Decimal("1.00"),
    timeframe="M1",
)
```

Estes objetos podem ser usados hoje para configuração e validação. A sequência de
integração planejada é `connect()`, `accounts.balance()`, `market.list_assets()`,
`market.get_timeframes(symbol)`, `market.get_candles(...)`,
`market.stream_candles(...)`, `orders.place(request)` e `orders.wait_result(id)`.
**As chamadas de integração ainda não estão implementadas.**

`get_timeframes` representará os tempos de operação disponíveis por ativo e
modalidade. Eles não devem ser confundidos com todas as resoluções de visualização
do gráfico. `Direction.CALL/PUT` é um contrato do SDK; o mapeamento para o payload
da corretora ainda será validado.

## Catálogo investigado do protocolo

O [catálogo HTTP/SockJS/STOMP](docs/protocol/README.md) reúne fontes públicas e
projeções sanitizadas da investigação de 2026-11-13. A
[matriz de cobertura](docs/protocol/coverage.md) relaciona cada operação atual do
SDK a contratos ou lacunas, por ambiente e modalidade. Três ordens de navegador
em TEST/OPTION/M1 sustentam apenas os cenários descritos; não validam ordens REAL
nem integração por Python. O suporte nativo para `interactionProof`, a negociação
completa e a reconciliação de envios ambíguos continuam pendentes.

O catálogo e seu schema têm [verificação offline](docs/protocol/README.md#validação-offline).
Validade estrutural pode passar com contratos incompletos; a checagem de prontidão
continua bloqueada para integração. As [evidências](tests/fixtures/protocol/README.md)
são projeções documentais, sem equivaler a frames brutos para validar parsers.
O [procedimento de coleta](docs/protocol/capture-workflow.md) exige autorização
específica e confirmação TEST para novas ações demo. Nenhuma mutação integra os
testes padrão. Esta entrega documental preserva o scaffold e não arquiva
automaticamente a mudança OpenSpec.

## Configuração e credenciais

`.env.example` contém apenas nomes de variáveis e valores ilustrativos. O SDK não
carrega `.env` automaticamente; `read_market.py` carrega o `.env` da raiz
explicitamente, preservando variáveis já definidas no processo.
O exemplo `inspect_scaffold.py` é offline e não
precisa de credenciais. O exemplo `read_market.py` mostra o contrato futuro e
informa explicitamente quando encontra uma funcionalidade pendente.

Senhas e tokens usam `SecretStr`. `get_secret_value()` fornece o valor real para
a futura camada de autenticação; não o use para logs. Dados pessoais não devem ser
incluídos em fixtures ou relatórios de erro. O scaffold não persiste sessões.

Erros de validação ocultam os valores de entrada na representação textual.
Para produzir detalhes estruturados para logs, use
`ValidationError.errors(include_input=False)`; o formato padrão de `errors()`
e `json()` ainda pode conter os dados recebidos.

## Estrutura

```text
src/ebinex_sdk/
├── client.py
├── config.py
├── exceptions.py
├── models/
├── services/
├── transports/
└── protocols/
tests/
├── unit/
├── integration/
└── fixtures/
examples/
docs/
```

Veja [arquitetura](docs/architecture.md) e [cobertura planejada](docs/roadmap.md).
Os contratos públicos desta versão de desenvolvimento podem mudar durante a
implementação da integração.
