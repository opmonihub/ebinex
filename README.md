# Ebinex SDK

Biblioteca Python assíncrona para sessão supervisionada e operações na Ebinex TEST.

**Estado atual:** autenticação, validação de conta TEST, inventário, saldo, candles
históricos M1/M5/M15, histórico de ordens e conexão SockJS/STOMP têm implementação nativa.
`connect()` restaura ou autentica, consulta o inventário e sincroniza o canal de
consultas em tempo real. `is_connected` indica STOMP estabelecido; a prontidão é
exposta separadamente por `readiness`.

Uma [ordem nativa TEST](docs/protocol/native-sdk-demo-order-report.json) foi
aceita sem `interactionProof`, liquidada e conferida por identidade, histórico e
agenda. A API pública foi homologada em duas ordens TEST independentes, com aceitação, liquidação e histórico exatos. O envio
exige `enable_test_orders=True`, journal protegido e preflight de prontidão/prazo;
não há prova de navegador fabricada ou reutilizada. Métodos fora do recorte
continuam explícitos. Não há suporte REAL homologado ou garantia de disponibilidade.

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

## Consultas TEST

```python
from ebinex_sdk import (
    AccountEnvironment,
    ClientConfig,
    Credentials,
    EbinexClient,
)
from pydantic import SecretStr

client = EbinexClient(
    credentials=Credentials(
        email="demo@example.invalid",
        password=SecretStr("exemplo-ficticio"),
    ),
    config=ClientConfig(environment=AccountEnvironment.TEST),
)

# Dentro de uma função async; as chamadas abaixo fazem acesso real à rede.
try:
    await client.connect()
    assets = await client.market.list_assets(mode="OPTION", timeframe="M1")
    connected = client.is_connected
    readiness = client.readiness
finally:
    await client.disconnect()
```

Os valores do exemplo são fictícios. Use credenciais fornecidas explicitamente
pelo consumidor. Construir o cliente não abre recursos. Para consultas HTTP sem
iniciar realtime, `await client.auth.authenticate(credentials)` também é possível;
sempre encerre com `disconnect()`.

`get_timeframes` retorna os tempos de operação disponíveis por ativo e
modalidade. Eles não devem ser confundidos com todas as resoluções de visualização
do gráfico. [Candles OPTION M1/M5/M15](docs/market-candles.md) podem ser esparsos: `CandleGapError`
expõe os dados reais e os intervalos ausentes. O
[histórico](docs/protocol/coverage.md) usa filtros e buscas limitadas; ausência numa
consulta não prova que uma tentativa nunca foi enviada.

`market.operation_surface()` reúne contas por aliases, ativos, modalidades e
timeframes em um snapshot imutável com geração e validade. [Descoberta e execução](docs/protocol/operation-surface.md)
são distintas: REAL é visível para inspeção, retrações inativas permanecem
documentadas e ordens continuam restritas a TEST/OPTION/M1. M5/M15 exigem
configuração nativa ativa para consulta e stream.

## Catálogo investigado do protocolo

O [catálogo HTTP/SockJS/STOMP](docs/protocol/README.md) reúne fontes públicas e
projeções sanitizadas e probes nativos documentados. A
[matriz de cobertura](docs/protocol/coverage.md) relaciona cada operação atual do
SDK a contratos ou lacunas, por ambiente e modalidade. Os relatórios de
[consultas](docs/protocol/native-read-only-report.json),
[histórico e candles](docs/protocol/native-history-market-report.json) e
[realtime](docs/protocol/native-realtime-report.json) sustentam contratos individuais
de autenticação, leitura e handshake. A
[janela nativa de uma hora](docs/protocol/native-sdk-session-60min-report.json)
foi concluída com 719 amostras READY, sem indisponibilidade amostrada.
O [resultado da primeira ordem](docs/protocol/native-demo-order-result.md)
distingue o diagnóstico de transporte da homologação da API pública.
O [probe da fachada](docs/protocol/native-sdk-session-report.json) também validou
conexão, consultas, reconexão e restart protegido em execução curta, sem ordens.
Ordens observadas no navegador não validam publicação nativa por Python.

O catálogo e seu schema têm [verificação offline](docs/protocol/README.md#validação-offline).
Validade estrutural pode passar com contratos incompletos; a checagem de prontidão
de ordens é avaliada separadamente por contrato e etapa. As [evidências](tests/fixtures/protocol/README.md)
são projeções documentais, sem equivaler a frames brutos para validar parsers.
O [procedimento de coleta](docs/protocol/capture-workflow.md) exige autorização
específica e confirmação TEST para novas ações demo. Nenhuma mutação integra os
testes padrão. [Fixtures de parser](tests/fixtures/parsers/README.md) são sintéticas
e separadas das projeções documentais. As changes concluídas ficam no
[arquivo OpenSpec](openspec/changes/archive/); contratos sem evidência continuam
explicitamente fora do suporte, mesmo após o arquivamento.

O [diagnóstico de carga M1](docs/m1-reliability-debug-2026-11-14.md) registra
50 tentativas TEST, as correções de concorrência e os limites dessa evidência.
As [ferramentas mantidas](tools/README.md) incluem validação offline e diagnósticos
manuais com opt-in; não integram o runtime distribuído no wheel.

## Configuração e credenciais

`.env.example` contém apenas nomes de variáveis e valores ilustrativos. O SDK não
carrega `.env` automaticamente. `read_market.py` lê somente variáveis já presentes
no processo e exige `--live-read-only` para acessar a rede. Sem essa opção, não
abre conexões nem consulta credenciais. `inspect_scaffold.py` permanece offline.

```powershell
# Depois de fornecer EBINEX_EMAIL e EBINEX_PASSWORD por um canal explícito:
uv run python examples/read_market.py --live-read-only
```

O exemplo restringe o ambiente a TEST, usa prazos de conexão/consulta e encerra
recursos em `finally`, sem imprimir conta, credenciais, tokens ou payloads.

Senhas e tokens usam `SecretStr`. `get_secret_value()` fornece o valor real para
a camada de autenticação; não o use para logs. Dados pessoais não devem ser
incluídos em fixtures ou relatórios de erro.

A [persistência protegida](docs/protected-storage.md) de autenticação é opt-in por
`AuthPersistenceConfig`. Ela usa chave externa, criptografia autenticada, permissões
privadas e proprietário exclusivo. `OrderJournalConfig` é separado: armazenar
token não habilita ordens. [Restauração](docs/session-restoration.md) exige validação
de identidade e TEST no servidor; invalidar autenticação preserva tentativas.

## Envio TEST com prazo e journal

`orders.place(request, *, timing=None)` usa uma única próxima vela M1 e retorna
a aceitação autoritativa; `orders.wait_result()` acompanha a liquidação. Para
sinais externos, forneça `OrderTiming` com identidade estável e alvo alinhado a
M1. Repetir uma identidade com intenção diferente é conflito. Timeout ou
cancelamento depois do marco de dispatch pode deixar resultado UNKNOWN e nunca
autoriza repetir a operação com outra identidade.

O investimento deve ser inteiro positivo. O preflight consulta preço de mercado
recente, elegibilidade, saldo, conta e prazo; o campo `price` fornecido pelo
consumidor não substitui a cotação nativa. O cutoff mínimo de cinco segundos e
os orçamentos de transporte/relógio são políticas locais, sem garantia do horário
de recepção pelo servidor. O SDK confere a agenda aceita e preserva a ordem real
se houver divergência ou horário ausente.

O [contrato de wire e autorização](docs/order-wire.md) documenta o opt-in, o
`asset=USDT` confirmado e sua diferença para o rótulo USD do saldo. O
[harness público](tools/native_order_homologation.py) é manual, exige limites
explícitos e nunca é executado pela suíte padrão. A comprovação nativa desse
harness será registrada separadamente do diagnóstico inicial.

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
├── protocols/
├── storage/
├── _context.py
├── _realtime.py
└── _broker_clock.py
tests/
├── unit/
├── integration/
└── fixtures/
examples/
docs/
```

Veja [arquitetura](docs/architecture.md), [contratos de sessão](docs/session-contracts.md)
e [roadmap](docs/roadmap.md).
Os contratos públicos desta versão de desenvolvimento podem mudar durante a
implementação da integração.
