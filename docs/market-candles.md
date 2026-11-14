# Candles OPTION M1, M5 e M15

`market.get_candles(symbol, "M1", *, start, end, limit=500)` consulta
`GET /dataProvider/aggregatedTrades` com Authorization e accountId da conta TEST
confirmada. Os parâmetros são `symbol`, `candleTimeFrame=M1`, `from`, `to` em
milissegundos Unix e `limit`. A consulta não faz login, não recarrega o inventário
e não inicia polling. Mudança de sessão/conta durante o I/O invalida a resposta.

`start` e `end` exigem timezone, precisão de milissegundos e `start < end`; os
valores são normalizados em UTC sem arredondar. M1, M5 e M15 estão implementados.
`limit` deve ser inteiro entre 1 e 500: esse teto e o padrão 500 são políticas
locais do SDK, não limites máximos comprovados do servidor.

A resposta observada é um array de registros `t/o/h/l/c/v`, com `t` inteiro em
milissegundos e valores OHLCV numéricos, normalmente strings. A projeção permite
somente esses campos, converte números em `Decimal` e timestamps em datetimes UTC.
Os candles são imutáveis e retornados em ordem crescente. Campos auxiliares como
`n/f/u/vw` não são interpretados. Booleanos, valores não finitos, preços não
positivos, volume negativo, OHLC inconsistente, timestamp desalinhado do timeframe,
duplicatas, registros fora do intervalo solicitado ou quantidade acima de `limit`
geram `TransportError`; dados inválidos não são descartados silenciosamente.

O SDK admite somente timestamps retornados dentro de `[start, end]`. Isso valida
a resposta localmente e não promete que o broker retornará ambos os extremos.
Não há paginação automática nem garantia de snapshot consistente. Um array vazio
é uma resposta vazia real; não representa integração ausente nem prova ausência
de negociação no intervalo.

## Séries esparsas e limites

Na consulta nativa documentada em
[native-history-market-report.json](protocol/native-history-market-report.json),
BTCUSDX e ETHUSDX com `limit=2` retornaram dois timestamps distantes dentro do
intervalo, deixando minutos intermediários ausentes. Essa amostra não sustenta
que `limit` devolva as primeiras linhas nem que o intervalo seja contínuo.

Quando timestamps retornados não são consecutivos no timeframe, a consulta levanta
`CandleGapError`, subclasse local de `TransportError`, disponível em
`ebinex_sdk.services.market`. A exceção contém:

- `candles`: tupla dos candles reais válidos, ordenados, sem dados fabricados.
- `gaps`: tupla de pares de datetimes UTC, indicando primeiro e último timestamp
  ausente entre dois candles recebidos, ambos inclusivos.

Exemplo de tratamento:

```python
from ebinex_sdk.services.market import CandleGapError

try:
    candles = await client.market.get_candles(
        "BTCUSDX",
        "M1",
        start=start,
        end=end,
        limit=2,
    )
except CandleGapError as gap:
    candles = gap.candles
    missing_timestamp_ranges = gap.gaps
    # Decidir explicitamente se uma amostra esparsa serve à análise.
```

O parser não inventa lacunas entre os extremos solicitados e o primeiro/último
registro retornado: filtros e limite podem omitir essas bordas. Uma sequência
recebida contínua ou com quantidade inferior ao limite também não prova
completude do intervalo. `CandleGapError` informa lacunas internas observáveis,
sem classificar a causa como perda de rede ou ausência de negócios e sem preencher
preços/volumes. Recuperação adicional é uma decisão explícita do consumidor.

## Streaming e evidência

`market.stream_candles(symbol, "M1")` retorna um iterador assíncrono de `Candle`.
A primeira leitura exige sessão e conta TEST válidas e STOMP conectado. O supervisor
inscreve `/topic/graph:{symbol}:M1` com ID e receipt novos e só libera dados após o
RECEIPT correspondente. O contrato observado é `data.event="trade"` e
`data.payload` com `t/o/h/l/c/v`; `t` identifica a abertura da vela em milissegundos.
Os valores usam o mesmo parser Decimal/UTC e as mesmas validações OHLCV do histórico.
O destino identifica símbolo e timeframe; se o envelope também os fornecer,
devem corresponder ao pedido. Eventos diferentes de `trade` são ignorados.

O stream emite atualizações da vela corrente, sem garantir que uma atualização
seja definitiva ou que a próxima vela confirme fechamento. Atualizações idênticas
são suprimidas; mudanças OHLCV no mesmo timestamp são emitidas. Timestamp regressivo
gera `TransportError`. Salto entre minutos gera `CandleGapError`, contendo as duas
velas recebidas e o intervalo ausente; não há preenchimento ou backfill automático.
O stream começa no primeiro evento recebido, sem consultar ou combinar histórico.
`candles_history` do canal de conta não participa desse caminho.

Cada consumidor tem fila limitada a `event_queue_size`. Consumidores do mesmo
destino compartilham uma inscrição de rede e recebem cópias locais independentes.
Um único leitor SockJS/STOMP continua atendendo a conexão inteira. Atualizações do
gráfico não entram na fila central de eventos de conta/ordens. Overflow de uma fila
de candles gera erro explícito naquele consumidor e não promove reconciliação de
ordens. O último consumidor remove a inscrição com UNSUBSCRIBE e receipt; se essa
confirmação falhar, o supervisor recupera a conexão para eliminar uma inscrição
remota de resultado incerto.

Desconexão, geração substituída ou perda de dados encerram o iterador com erro.
O supervisor recupera a sessão, mas não promete replay nem continuidade do stream
anterior: o consumidor precisa decidir sobre a lacuna e criar outro iterador após
reconexão. Não há polling de histórico para imitar tempo real. Cancelar uma leitura
pendente libera a inscrição; ao interromper um loop por `break`, feche explicitamente
o gerador, por exemplo com `aclosing`:

```python
from contextlib import aclosing

async with aclosing(client.market.stream_candles("BTCUSDX", "M1")) as candles:
    async for candle in candles:
        process_current_candle(candle)
        if should_stop():
            break
```

A [consulta nativa do gráfico](protocol/native-m1-stream-report.json), em conta TEST
confirmada e sem ordens, observou em oito segundos por ativo 20 mensagens BTCUSDX e
quatro ETHUSDX, com receipts de SUBSCRIBE e UNSUBSCRIBE. A
[projeção documental](../tests/fixtures/protocol/native-m1-stream-contract.json)
mantém somente dados públicos e limitações. Isso verifica o contrato de transporte
na amostra, sem comprovar continuidade de longa duração, replay ou disponibilidade
de qualquer símbolo fora dos ativos consultados.

Os testes são offline e usam respostas sintéticas para ordenação, números exatos,
envelope, range, limit, lacunas, timezone, revogação e isolamento de geração.
As consultas nativas não enviaram ordens. Os testes do stream são sintéticos e cobrem
receipt, compartilhamento/isolamento, cancelamento, perda durante inscrição,
overflow, timestamps e reinício explícito em outra geração; não são capturas nativas.
O [probe da fachada](protocol/native-sdk-session-report.json)
também verificou a chamada pública em BTCUSDX/ETHUSDX: dois candles por ativo,
sem lacuna interna nessa amostra. Isso não invalida a resposta esparsa anterior.

## Expansão de leitura M5/M15

`get_candles` e `stream_candles` aceitam M5/M15 com `mode="OPTION"`, o padrão.
Antes da consulta ou inscrição adicional, verificam o inventário da sessão/conta:
mercado OPEN, modalidade ACTIVE e timeframe configurado. O cache respeita a mesma
geração e seu TTL; não há allowlist fixa de símbolos. M1 preserva seu contrato de
consulta anterior, sem acrescentar uma requisição de inventário por chamada.

O intervalo de alinhamento e de lacunas passa a ser 300 s em M5 e 900 s em M15.
O destino de stream é `/topic/graph:{symbol}:{timeframe}`, com o mesmo envelope
`trade` e validações de símbolo, timeframe, geração, OHLCV e continuidade. Não há
agregação sintética de candles M1 para simular esses timeframes.

H1/D1 e modos de retração não possuem suporte de candles liberado. São recusados
com `UnsupportedMarketError` antes do I/O da operação, em vez de retornarem dados
vazios. `get_timeframes` recusa modalidades ausentes ou INACTIVE com o mesmo tipo.

A [amostra de transporte](protocol/native-option-timeframe-market-report.json)
confirmou histórico e `trade` em CRXUSDT M5/M15, além dos receipts. Uma
[amostra posterior da API pública](protocol/native-option-timeframe-public-api-report.json)
validou três candles históricos e uma atualização por timeframe, com liberação
de listeners e inscrições. A [fixture documental](../tests/fixtures/protocol/native-option-timeframe-market-projection.json)
mantém essas amostras separadas. Foram leituras TEST, sem ordens; não comprovam
execução, liquidação, continuidade prolongada ou disponibilidade universal.
