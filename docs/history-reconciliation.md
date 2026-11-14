# Histórico TEST e reconciliação

`orders.history`, `get`, `wait_result` e `reconcile` usam somente o contrato
verificado `GET /orders`, com Authorization e accountId da conta TEST confirmada.
Não existe consulta inventada por `/orders/{id}` e nenhum desses métodos publica
ordens. `orders.place` permanece explicitamente não implementado.

```python
# Sessão e conta TEST já confirmadas no mesmo cliente.
orders = await client.orders.history(
    symbols=("BTCUSDX", "ETHUSDX"),
    timeframes=("M1",),
    page_size=2,
    max_pages=2,
    limit=4,
    timeout=10,
)

result = await client.orders.reconcile(
    client_order_id="identidade-interna-ficticia",
    symbols=("BTCUSDX",),
    max_pages=10,
    timeout=10,
)
```

Os símbolos são filtros explícitos obrigatórios nesta implementação. Omitir
`symbols`, passar lista vazia ou filtros inválidos gera `OrderError` antes da
requisição. A assinatura anterior com `limit` continua aceita, mas exige esse
filtro adicional para efetuar a consulta. A biblioteca não usa uma allowlist fixa,
um filtro vazio presumido como “todos”, nem cria outro serviço de mercado para
iniciar tarefas de inventário implicitamente.

## Filtros e limites

Os parâmetros de wire são `candleTimeFrames`, `symbols`, `statuses`, `page` e
`size`. Listas de filtros são strings separadas por vírgula, sem serialização JSON.
A primeira página é zero. Timeframes padrão: M1. Status padrão: PENDING, OPEN,
CANCELED, REFUNDED, WIN e LOSE. A consulta nativa observou WIN/LOSE; CANCELED e
REFUNDED vêm do contrato do cliente público e do filtro aceito, sem homologação
nativa de registros desses estados.

Defaults: `limit=100`, `page_size=100`, `max_pages=10`, `timeout=10` segundos.
Limites locais máximos: 10.000 resultados, 1.000 itens por página e 100 páginas.
Esses tetos são políticas do SDK, não garantias do servidor. A consulta termina
por página curta, limite de resultados, orçamento de tempo/páginas ou página
repetida sem novos IDs. IDs exatos são deduplicados; resultados terminais não
regridem diante de páginas antigas OPEN/PENDING. Identidade ou desfechos terminais
contraditórios falham com `TransportError`.

`history()` retorna um recorte limitado e pode retornar evidência parcial após
expirar o orçamento. Uma tupla vazia não prova inexistência. Para decidir sobre
uma tentativa, use `reconcile()`, que informa `complete` e `pages_examined`.
Mesmo uma busca marcada completa cobre somente os filtros e a visão do servidor
naquele instante; ausência continua inconclusiva.

Toda página valida sessão, conta e generation antes e depois da requisição.
Troca de contexto ou resposta com conta/ambiente divergente é rejeitada. Resposta
que desrespeita os filtros explícitos também falha. Não há fallback para REAL.

## Projeção segura

O parser permite somente campos necessários à ordem: IDs, símbolo, direção
BULL/BEAR traduzida para CALL/PUT, investimento, timeframe, modalidade, status,
profit e horários autoritativos. Dinheiro usa `Decimal`; datas precisam de fuso
e são normalizadas para UTC. Duração aceita é a diferença inteira positiva entre
candleStartTime e candleEndTime, quando ambos existem; horários ausentes não são
reconstruídos.

O subtipo `HistoricalOrder` acrescenta `broker_created_at` e `accepted_end_at`
aos campos `accepted_entry_at` e `accepted_duration` já disponíveis em `Order`.
IDs privados ficam fora de repr. `userEmail`, `userIp`, outros dados pessoais e
extensões não entram em `raw`, que permanece vazio. Estrutura, status ou valores
não suportados geram erro sanitizado sem exceção original em `__context__` ou
`__cause__`.

## Correlação e resultados

`reconcile(*, broker_order_id=None, client_order_id=None, symbols=..., ...)`
exige ao menos um ID exato e retorna `ReconciliationResult`:

- `CONFIRMED`: um registro autoritativo corresponde aos IDs informados e à conta.
  Pode representar ordem PENDING/OPEN ainda não liquidada.
- `INCONCLUSIVE`: ausência, legado sem clientOrderId, IDs conflitantes ou busca
  parcial sem correspondência. Isso preserva UNKNOWN e proíbe repetir a tentativa.
- `REJECTED`: discriminante reservado. Ainda não há contrato de rejeição explícita
  verificado que permita produzi-lo neste caminho. CANCELED/REFUNDED são evidência
  de uma ordem existente, não prova de que nunca foi enviada.

Se ambos os IDs forem fornecidos, ambos precisam corresponder ao mesmo registro.
Horário/símbolo/direção parecidos não substituem um ID ausente. Registros legados
podem ser encontrados por broker ID conhecido, mas não provam correspondência a
um clientOrderId ausente.

`get(order_id, *, symbols=..., ...)` procura o broker ID exato nesse histórico.
Falta de correspondência gera `ReconciliationInconclusiveError`, subtipo de
`OrderSubmissionUnknownError`, com o resultado tipado em `.result`.

`wait_result(order_id, *, symbols=..., timeout=10, poll_interval=0.5, max_polls=10)`
faz consultas limitadas até receber WIN, LOSE, CANCELED ou REFUNDED. O prazo é
monotônico e cobre a operação inteira; `max_polls` é limitado a 100. Expiração ou
limite de polls gera erro inconclusivo, preservando a ordem OPEN/PENDING quando
já observada. Cancelamento propaga `CancelledError` sem iniciar outra consulta.
Falha de rede ou autenticação não autoriza retry de envio.

Os modelos estão em `ebinex_sdk.models.reconciliation`. Os testes de
`test_history_reconciliation.py` usam respostas sintéticas offline. A evidência
nativa de leitura fica no relatório separado de protocolo; ela não homologa
envio, aquisição de prova, transições de journal ou reconciliação automática no
restart. A correlação pura pode classificar eventos perdidos e tentativas
restauradas por IDs, mas a integração do supervisor/journal permanece separada.
