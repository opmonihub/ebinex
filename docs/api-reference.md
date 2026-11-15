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
| `client.is_connected` | `bool`: STOMP estabelecido |
| `client.readiness` | `ReadinessSnapshot` imutável; requisitos e motivos, incluindo `orders_ready` |
| `await client.auth.login(credentials)` | `Session`: login explícito e confirmação de identidade/TEST |
| `await client.auth.authenticate(credentials=None)` | `Session`: restaura primeiro; credenciais permitem login quando aplicável |
| `await client.auth.restore()` | `Session \| None`: restaura e valida no servidor |
| `await client.auth.invalidate_local()` | Invalida autenticação local e persistida; preserva journal |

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
| `await client.market.list_assets(*, mode="OPTION", timeframe=None)` | `tuple[Asset, ...]`: ativos elegíveis pelo filtro; `mode=None` inclui todo o inventário |
| `await client.market.get_asset(symbol)` | `Asset`: busca exata no inventário completo |
| `await client.market.get_timeframes(symbol, *, mode="OPTION")` | `tuple[str, ...]`: configuração de modalidade ativa; ausência/inatividade é erro |
| `await client.market.operation_surface()` | `OperationSurface`: snapshot de contas por aliases, ativos e suporte por timeframe |
| `await client.market.get_candles(symbol, timeframe, *, start, end, limit=500, mode="OPTION")` | `tuple[Candle, ...]`: OHLCV `Decimal`, datas UTC e lacunas explícitas |
| `client.market.stream_candles(symbol, timeframe, *, mode="OPTION")` | `AsyncIterator[Candle]`: atualizações; consumir com `async for` e fechar ao interromper |

Candles aceitam OPTION M1/M5/M15. M5/M15 exigem configuração OPEN/ACTIVE para o
ativo; H1/D1 e retrações não têm suporte de candles. `CandleGapError`, importado
de `ebinex_sdk.services.market`, expõe dados reais e intervalos ausentes.
`stream_ticker()` e `stream_order_book()` levantam `FeatureNotImplementedError`.
Configurações e elegibilidade são dinâmicas. `get_asset` usa símbolo exato;
`get_timeframes` recusa modalidade ausente/inativa com `UnsupportedMarketError`.
Um ativo OPEN sem modalidade ACTIVE não é elegível. Aliases da superfície valem
somente naquele snapshot e não são IDs para selecionar conta.

## Limites de candles

`start` e `end` exigem fuso, precisão de milissegundos e `start < end`.
`limit` aceita de 1 a 500. Retornos usam OHLCV `Decimal`, datas UTC e ordenação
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

async with aclosing(client.market.stream_candles("BTCUSDX", "M1")) as candles:
    async for candle in candles:
        process_current_candle(candle)
        if should_stop():
            break
```

## Ordens

| API | Retorno e comportamento |
| --- | --- |
| `await client.orders.place(request, *, timing=None)` | `Order`: aceite autoritativo TEST/OPTION/M1; não aguarda liquidação |
| `await client.orders.history(*, symbols=..., ...)` | `tuple[Order, ...]`: recorte de histórico, possivelmente parcial |
| `await client.orders.get(order_id, *, symbols=..., ...)` | `Order`: ID exato; pode usar estado já conhecido, sem regredir terminal |
| `await client.orders.wait_result(order_id, *, symbols=..., ...)` | `Order`: estado terminal confirmado dentro dos limites |
| `await client.orders.reconcile(*, broker_order_id=None, client_order_id=None, symbols=..., ...)` | `ReconciliationResult`: ao menos um ID exato obrigatório |
| `client.orders.diagnostics` | Contadores e últimas latências, sem IDs privados; não são percentis |

`place` exige `request.price=None`: o SDK obtém a cotação nativa atual e recusa
preços fornecidos pelo consumidor.

`symbols` é obrigatório nas buscas que consultam histórico, apesar do default
`None` nas assinaturas. Use tupla explícita, por exemplo `("BTCUSDX", "ETHUSDX")`.
`timeframes=("M1",)`, `page_size=100`, `max_pages=10` e `timeout=10.0` são os
defaults comuns. `history` também recebe `limit=100` e filtro `statuses`.
`wait_result` recebe `poll_interval=0.5` e `max_polls=10`, limitado a 100 polls.
Uma espera M1 pode precisar de orçamento explícito maior que o default de dez segundos.

`ReconciliationStatus.CONFIRMED` pode indicar PENDING/OPEN, sem liquidação.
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
| Autenticação e conta | `Credentials`, `Session`, `Account`, `AccountEnvironment`, `Balance` |
| Mercado | `Asset`, `AssetMode`, `Candle`, `OperationSurface` e projeções `*Surface` |
| Execução | `OrderRequest`, `Direction`, `OrderTiming`, `OrderCorrelation`, `Order`, `HistoricalOrder` |
| Estado | `ReadinessSnapshot`, `ConnectionState`, `BrokerClockEstimate`, `ReconciliationResult`, `ReconciliationStatus` |

Os modelos preservam `Decimal`, datas com fuso e imutabilidade. `OrderTiming`
exige identidade estável e alvo UTC alinhado a M1; construir o modelo não agenda
uma publicação. IDs ocultos no `repr` podem aparecer em serialização explícita.

Erros derivam de `EbinexError`. Os grupos principais são `AuthenticationError`,
`TransportError`, `OrderError` e `StorageError`. `InterventionRequiredError`
sinaliza desafio. Erros de deadline, conflito, agenda e envio ambíguo têm tipos
próprios. A [referência de diagnóstico](troubleshooting.md) explica como reagir
sem perder a identidade ou inferir que uma ordem nunca foi enviada.
