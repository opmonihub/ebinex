# Ordens nativas TEST/OPTION (M1/M5/M15)

[Índice](README.md) · [API](api-reference.md) · [Cobertura](protocol/coverage.md)

`orders.place(request, *, timing=None)` publica somente com
`Config(enable_test_orders=True)`, sessão e conta TEST confirmadas e
`JournalConfig` protegido. O padrão continua sendo somente consulta.
O contrato observado omite `interactionProof`; não há aquisição de telemetria
ou dependência de navegador. Não constitui suporte oficial, universal ou REAL.

```python
# Trecho de API: pressupõe cliente já conectado e journal protegido configurado.
from datetime import datetime, timezone
from decimal import Decimal

from ebinex_sdk import OrderRequest, Timing
from ebinex_sdk.models.enums import Direction

request = OrderRequest(
    symbol="BTCUSDX",
    direction=Direction.CALL,
    investment=Decimal("1"),
    timeframe="M1",
)
# O consumidor obtém a próxima vela pelo relógio sincronizado do broker.
timing = Timing(
    signal_id="identidade-estavel-do-sinal",
    entry_at=datetime(2030, 1, 1, 12, 1, tzinfo=timezone.utc),
)
# accepted = await client.orders.place(request, timing=timing)
# result = await client.orders.wait(
#     accepted.id, symbols=(request.symbol,), timeout=150, max_polls=100,
# )
```

A data fictícia acima ilustra o formato; alvos além da próxima vela são
rejeitados. Sem `timing`, o SDK fixa uma próxima vela e gera identidade uma vez.
Investimento deve ser inteiro positivo; CALL/PUT tornam-se BULL/BEAR. Ativo,
configuração OPTION (M1/M5/M15), saldo e preço atual são verificados antes do envio.
`request.price` deve permanecer `None`: o SDK obtém a cotação nativa atual e
recusa preços fornecidos pelo consumidor.
O rótulo USD do saldo não representa o campo de execução `asset=USDT`.

O alvo permanece fixo durante recuperação. A janela fecha pelo menos cinco
segundos antes da vela, descontando orçamento de transporte e incerteza do
relógio. O deadline monotônico é conferido também sob o lock de envio.
Isso limita o início local; não garante recepção do servidor no horário.

Chamadas concorrentes entram em uma fila limitada do cliente. O SDK serializa
preparo, publicação e espera pelo aceite autoritativo; depois do aceite, outras
ordens podem ser enviadas enquanto a anterior aguarda liquidação. Cada chamada
conserva seu deadline e obtém cotação após ser admitida. Ambiguidade ou erro de
agenda bloqueia chamadas já enfileiradas, que ficam NOT_SENT sem substituir alvo.
Sinais independentes posteriores mantêm a política de observação sem replay.
Falha de journal bloqueia execução nesse cliente até seu encerramento; abrir
outro exige novamente validação do armazenamento e reconciliação.

O journal persiste intenção, hash e `clientOrderID` estável antes de publicar;
`DISPATCHING` deve estar durável e confirmado antes dos bytes. Chamadas iguais
com a mesma identidade acompanham a tentativa existente. Mudança da intenção
gera `OrderConflictError`. Uma identidade ambígua nunca autoriza retry, mesmo
após restart. O SDK não promete execução exactly-once no servidor.

`place` retorna aceitação autoritativa, normalmente PENDING. RECEIPT STOMP
isolado não basta. `get`, `wait` e `reconcile` acompanham IDs exatos,
preservando OPEN e estados terminais sem regressão. Busca sem resultado
permanece inconclusiva. Não há inferência de WIN/LOSE pelo preço.

Cancelamento antes de dispatch preserva NOT_SENT; depois do marco durável,
sem aceitação conhecida, preserva UNKNOWN e propaga cancelamento. Timeout ou
erro após esse marco usa `OrderUnknownError`. Restart reconcilia
DISPATCHING/UNKNOWN sem publicar novamente e não reproduz intenções não enviadas.
Depois da classificação, sinais independentes podem prosseguir.

Agenda aceita diferente do alvo usa `ScheduleMismatchError`; ausência de
horário/duração autoritativos usa `ScheduleUnverifiedError`. Ambos preservam
a ordem real em `error.order`, suspendem prontidão e permitem acompanhamento.
Não provocam cancelamento automático ou segundo envio.

`orders.metrics` contém contadores e tempos em milissegundos, sem identidades
de conta, sinal ou ordem. São últimas amostras/contagens, sem percentis presumidos.
O [harness manual](../tools/homologate.py) limita operações TEST
explicitamente e produz relatório sanitizado separado da suíte offline.

O [diagnóstico](troubleshooting.md#problemas-conhecidos) resume os problemas
de concorrência e journal, sem usar ganho/perda como critério.

Para um exemplo executável completamente offline, o cenário
[`test_public_order_path_accepts_pending_and_tracks_terminal`](../tests/unit/test_execution.py)
usa HTTP e WebSocket falsos identificados como `synthetic`, junto de um journal
real cifrado. Ele executa login → TEST → realtime → `place` PENDING → OPEN → WIN:

```powershell
uv run pytest tests/unit/test_execution.py -q
```

Os resultados desse cenário são simulados; não representam integração com a
corretora. `accounts.profile`, `auth.logout`, `market.ticker` e
`market.book` continuam levantando `FeatureNotImplementedError`.
