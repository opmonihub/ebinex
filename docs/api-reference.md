# Referência da API pública

[Índice](README.md) · [Configuração](configuration.md) · [Cobertura](protocol/coverage.md)

Importe o cliente, configuração, modelos e erros públicos de `ebinex_sdk`.
As operações de I/O são assíncronas; propriedades e a criação de modelos não
abrem conexões. Os detalhes de cada método estão nos documentos vinculados.

## Cliente e sessão

```text
EbinexClient(credentials=None, config=None, *, http=None, websocket=None,
             websocket_factory=None, clock=None, auth_store=None, journal=None)
```

| API | Retorno e comportamento |
| --- | --- |
| `await client.connect()` | Restaura/autentica, confirma TEST, carrega inventário e sincroniza realtime |
| `await client.disconnect()` | Encerra recursos e libera stores próprios; preserva arquivos protegidos |
| `async with client` | Conecta na entrada e desconecta na saída |
| `client.connected` | `bool`: STOMP estabelecido |
| `client.readiness` | `Readiness` imutável; requisitos e motivos, incluindo `orders_ready` |
| `await client.auth.login(credentials)` | `Session`: login explícito e confirmação de identidade/TEST |
| `await client.auth.ensure(credentials=None)` | `Session`: restaura primeiro; credenciais permitem login quando aplicável |
| `await client.auth.restore()` | `Session \| None`: restaura e valida no servidor |
| `await client.auth.clear()` | Invalida autenticação local e persistida; preserva journal |

Clientes encerrados exigem uma nova instância. `auth.logout()` levanta
`FeatureNotImplementedError`: invalidação local não é revogação remota.
Veja [configuração e sessão persistida](configuration.md#sessão-persistida).

## Contas

| API | Retorno e comportamento |
| --- | --- |
| `await client.accounts.list()` | `tuple[Account, ...]`: contas regulares; auxiliares SPOT excluídas |
| `await client.accounts.select(account_id)` | `Account`: seleção TEST, geração e vínculo protegido revalidados |
| `await client.accounts.balance()` | `Balance`: valor `Decimal` da conta selecionada |

Seleção recusa tentativas ativas ou não resolvidas da conta anterior. IDs e saldo
são privados. `accounts.profile()` continua sem implementação homologada.

## Mercado

| API | Retorno e comportamento |
| --- | --- |
| `await client.market.assets(*, mode="OPTION", timeframe=None)` | `tuple[Asset, ...]`: ativos elegíveis pelo filtro; `mode=None` inclui todo o inventário |
| `await client.market.asset(symbol)` | `Asset`: busca exata no inventário completo |
| `await client.market.timeframes(symbol, *, mode="OPTION")` | `tuple[str, ...]`: configuração de modalidade ativa; ausência/inatividade é erro |
| `await client.market.surface()` | `Surface`: snapshot de contas por aliases, ativos e suporte por timeframe |
| `await client.market.candles(symbol, timeframe, *, start=None, end=None, limit=500, mode="OPTION")` | `tuple[Candle, ...]`: OHLCV `Decimal`, datas UTC e lacunas explícitas |
| `client.market.stream(symbol, timeframe, *, mode="OPTION")` | `AsyncIterator[Candle]`: atualizações; consumir com `async for` e fechar ao interromper |

Candles aceitam OPTION M1/M5/M15/M30/H1/D1 (H4 retorna HTTP 500 no servidor e permanece recusado). M5/M15 exigem configuração OPEN/ACTIVE para o ativo; M30/H1/D1 exigem ativo presente no inventário. Streams aceitam apenas M1/M5/M15. `CandleGapError` (importável de `ebinex_sdk` ou `ebinex_sdk.services.market`) expõe dados reais e intervalos ausentes. `market.ticker()` e `market.book()` levantam `FeatureNotImplementedError`.
Configurações e elegibilidade são dinâmicas. `asset` usa símbolo exato;
`timeframes` recusa modalidade ausente/inativa com `MarketError`.
Um ativo OPEN sem modalidade ACTIVE não é elegível. Aliases da superfície valem
somente naquele snapshot e não são IDs para selecionar conta.

## Limites de candles

`start` e `end` são opcionais (quando omitidos, o SDK calcula a janela alinhada ao último candle até `limit`); quando fornecidos, exigem fuso, precisão de milissegundos e `start < end`.
`limit` aceita de 1 a 2000. Retornos usam OHLCV `Decimal`, datas UTC e ordenação
crescente; dados inválidos são erro, sem descarte silencioso. Uma resposta vazia
ou curta não prova completude do intervalo.

`CandleGapError.candles` contém os candles válidos; `.gaps` contém pares de datas
UTC com o primeiro e o último timestamp ausentes entre candles, inclusive.
Não há preenchimento automático das lacunas nem inferência nas bordas do pedido.

O stream emite atualizações da vela corrente, sem garantir fechamento; duplicatas
exatas são suprimidas. Lacuna, regressão de timestamp, overflow ou desconexão
encerra o iterador. O consumidor decide como recuperar dados e reiniciar.
Ao interromper um loop, feche o gerador, por exemplo com `aclosing`:

```python
from contextlib import aclosing

async with aclosing(client.market.stream("BTCUSDX", "M1")) as candles:
    async for candle in candles:
        process_current_candle(candle)
        if should_stop():
            break
```

## Ordens

| API | Retorno e comportamento |
| --- | --- |
| `await client.orders.place(request, *, timing=None)` | `Order`: aceite autoritativo TEST/OPTION (M1/M5/M15); não aguarda liquidação |
| `await client.orders.history(*, symbols=None, timeframes=None, ...)` | `tuple[Order, ...]`: recorte de histórico via `GET /orders`, possivelmente parcial |
| `await client.orders.get(order_id, *, symbols=None, timeframes=None, ...)` | `Order`: ID exato; pode usar estado já conhecido, sem regredir terminal |
| `await client.orders.wait(order_id, *, symbols=None, timeframes=None, ...)` | `Order`: estado terminal confirmado dentro dos limites |
| `await client.orders.reconcile(*, broker_order_id=None, client_order_id=None, symbols=None, timeframes=None, ...)` | `ReconcileResult`: ao menos um ID exato obrigatório |
| `await client.orders.report(*, date_from=None, date_to=None, ...)` | `ReportPage`: relatório paginado via `GET /report/operations` (sem `clientOrderId`) |
| `await client.orders.filters()` | `Filters`: filtros disponíveis via `GET /report/operationFilters` |
| `await client.orders.stats(*, ...)` | `Stats`: contagens, receita e assertividade via `GET /report/operationsStatistics` |
| `await client.orders.revenue(*, ...)` | `tuple[RevenuePoint, ...]`: série diária via `GET /report/operationsRevenue` |
| `await client.orders.composition(order_id, *, before=20, after=20)` | `tuple[CandleSlice, ...]`: candles em torno da ordem via `GET /orders/{id}/candlesComposition` |
| `client.orders.metrics` | Contadores e últimas latências, sem IDs privados; não são percentis |

`place` exige `request.price=None`: o SDK obtém a cotação nativa atual e recusa
preços fornecidos pelo consumidor.

Quando `symbols=None`, `history`/`reconcile` resolvem automaticamente os símbolos do inventário atual (e `get`/`wait` usam primeiro o símbolo/timeframe do cache/journal da ordem). Tupla vazia `symbols=()` continua sendo erro.
`timeframes=None` usa `("M1", "M5", "M15")` por padrão; `page_size=100`, `max_pages=10` e `timeout=10.0` são os defaults comuns. `history` também recebe `limit=100` e filtro `statuses`.
`wait` recebe `poll_interval=0.5` e `max_polls=10`, limitado a 100 polls.
Uma espera M1 pode precisar de orçamento explícito maior que o default de dez segundos.

`ReconcileStatus.CONFIRMED` pode indicar PENDING/OPEN, sem liquidação.
`INCONCLUSIVE` preserva a ambiguidade; `REJECTED` está reservado a evidência
autoritativa ainda não homologada nesse caminho. Ausência não autoriza reenvio.
Veja [execução](order-execution.md).

## Histórico e reconciliação

Buscas usam somente `GET /orders`, conta TEST e filtros explícitos. Não há
endpoint presumido `/orders/{id}`. Os status padrão são PENDING, OPEN, CANCELED,
REFUNDED, WIN e LOSE. Limites locais máximos: 10.000 resultados, 1.000 itens por
página e 100 páginas. Expiração do orçamento pode devolver um recorte parcial.
Página curta, ausência ou `complete=True` cobrem somente os filtros consultados.

IDs exatos são deduplicados e terminais não regridem. `reconcile` exige ao menos
um broker ID ou client ID; se ambos forem fornecidos, devem corresponder ao mesmo
registro. Horário/símbolo semelhantes não substituem identidade. O resultado
expõe `complete` e `pages_examined`, preservando INCONCLUSIVE quando não há
confirmação autoritativa. Timeout não permite repetir a publicação.

## Modelos e erros

| Grupo | Tipos principais |
| --- | --- |
| Autenticação e conta | `Credentials`, `Session`, `Account`, `Environment`, `Balance` |
| Mercado | `Asset`, `AssetMode`, `Candle`, `Surface` e projeções `*Surface` |
| Execução | `OrderRequest`, `Direction`, `Timing`, `Correlation`, `Order`, `HistoryOrder` |
| Estado | `Readiness`, `ConnState`, `ClockSample`, `ReconcileResult`, `ReconcileStatus` |
| Relatórios | `ReportPage`, `ReportRow`, `Filters`, `FilterOption`, `Stats`, `RevenuePoint`, `CandleSlice` |

Os modelos preservam `Decimal`, datas com fuso e imutabilidade. `Timing`
exige identidade estável e alvo UTC alinhado ao limite de minuto; construir o modelo não agenda
uma publicação. IDs ocultos no `repr` podem aparecer em serialização explícita.

Erros derivam de `EbinexError`. Os grupos principais são `AuthError`,
`TransportError`, `OrderError` e `StorageError`. `ChallengeError`
sinaliza desafio. Erros de deadline, conflito, agenda e envio ambíguo têm tipos
próprios. A [referência de diagnóstico](troubleshooting.md) explica como reagir
sem perder a identidade ou inferir que uma ordem nunca foi enviada.
