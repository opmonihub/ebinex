# Contrato nativo de ordens TEST OPTION/M1

O parser de eventos também projeta os envelopes OPTION M5/M15 observados pelo
navegador, sem liberar sua publicação. `validate_option_schedule` verifica o
timeframe, entrada e duração de 60/300/900 segundos e levanta erro tipado com a
ordem aceita preservada quando a agenda diverge ou falta. Uma projeção não é
aceitação de intenção: conta, IDs, símbolo, direção e valor continuam sendo
comparados ao journal. O histórico de recuperação usa o timeframe da tentativa.
Veja [evidência e horários](protocol/operation-surface.md) para os limites da
captura e do diagnóstico experimental.

A execução exige `ClientConfig(enable_test_orders=True)` explícito. O padrão é
`False`. O snapshot `authorization_ready` indica opt-in habilitado, configuração
TEST, sessão atual válida, conta TEST confirmada e contexto não fechado. Os demais
requisitos continuam separados: heartbeat, relógio, inscrições, handshake,
reconciliação e journal protegido precisam estar prontos para `orders_ready`.
Nenhum construtor faz I/O ou lê `.env`.

`proof_available` permanece falso no contrato nativo sem prova. Para compatibilidade
com snapshots antigos, o requisito de autorização do snapshot aceita
`authorization_ready` ou `proof_available`; se ambos forem falsos, preserva o
motivo `proof_unavailable`. Esse motivo legado significa autorização indisponível,
sem afirmar que o servidor exige uma prova de navegador. O publisher e o preflight
validam o opt-in e o contexto TEST efetivos antes de bytes; montar um snapshot
manualmente não autoriza transporte.

## Evidência e limites

A [ordem diagnóstica nativa](protocol/native-sdk-demo-order-report.json) foi aceita
em TEST/BTCUSDX/M1 sem `interactionProof`, com correlação exata, agenda e histórico
confirmados. Isso sustentou a revisão explícita do design para o recorte TEST.
Uma amostra não estabelece suporte oficial, estabilidade universal, REAL ou todos
os cenários de erro. Não são extraídas provas de browser nem fabricadas interações.
Novos desafios de autenticação ou contratos desconhecidos exigem falha explícita.

## Construção do wire

Os helpers puros de `services/_order_wire.py` não publicam nem autenticam.
`parse_default_asset` lê o array bruto de `/parameters`, encontra exatamente um
registro `key="DEFAULT_COIN"` e valida `value="USDT"`, único asset nativo
verificado neste recorte. O dicionário `parameters.DEFAULT_COIN.value` do frontend
é uma transformação posterior. Duplicatas, casing inesperado, objeto já mapeado
ou asset diferente falham. O rótulo USD do saldo é apresentação; não substitui
DEFAULT_COIN e não envolve conversão monetária implícita.

`build_option_payload` recebe `OrderRequest` OPTION/M1, conta, identidade estável
de cliente, início fixado da vela, preço Decimal e asset validado. Investimento
inteiro positivo vira string, CALL/PUT vira BULL/BEAR e preço vira número JSON.
Valores não finitos ou sem representação decimal preservada por esse número
falham antes de publicação. Símbolo exige casing e caracteres de wire válidos.

O destino é `/user/topic/execute`; o corpo contém `binaryOrderType`, `accountId`,
`candleTimeFrame`, `symbol`, `direction`, `invest`, `asset`, `candleEndTime`,
`price` e `clientOrderId`. Não contém `interactionProof`. O início exige timezone
e alinhamento de minuto UTC; `candleEndTime` é esse início mais 60 segundos em
milissegundos Unix. Para um sinal cuja próxima vela é 11:27, o término é 11:28:
a fórmula corresponde a `floor(broker_now/T)*T+2*T`, com T de um minuto.
O helper não escolhe nem desloca o alvo; relógio, idade do preço e deadline
pertencem ao preflight imediatamente anterior ao dispatch.

## Projeção de eventos

`parse_order_event` aceita ACK no topo em `/user/topic/execute` e
`data.event="single_user_order"` com `data.payload` em `/user/topic/TEST`.
Datas aware ISO e timestamps inteiros em milissegundos são normalizados a UTC.
IDs, conta, ambiente TEST, modalidade OPTION, timeframe M1, direção, status e
valores monetários são validados. Somente campos permitidos chegam ao `Order`;
`raw` permanece vazio. Informações auxiliares do servidor não são copiadas.
O preço de execução recebido é validado, mas não é inserido em `Order.request`:
essa projeção de intenção mantém `price=None`, como o histórico, para preservar
a identidade entre ACK, eventos e reconciliação. O preço fresco usado no envio
continua sendo validado separadamente pelo builder e pelo preflight.

Horários de agenda ausentes permanecem ausentes: o executor precisa sinalizar
agenda não verificada. Uma duração aceita diferente de 60 segundos é preservada
para diagnosticar divergência, sem reescrever a ordem real. Datas regressivas
ou sem fuso falham explicitamente. Um início aceito desalinhado é preservado para
que o executor informe a ordem real junto à divergência de agenda. Duração positiva
fracionária, não representável pelo campo inteiro, permanece não verificada
(`accepted_duration=None`); o horário inicial recebido continua preservado.

Destinos estrangeiros e eventos de domínio diferentes retornam `None`. Eventos
de erro de criação também não são convertidos em rejeição: o contrato de erro
autoritativo ainda exige evidência própria. Uma ordem válida de outra identidade
de cliente pode ser projetada, mas a aceitação de uma tentativa requer correlação
exata no executor, incluindo client ID, broker ID quando conhecido, conta e
intenção. Timeout, erro não correlacionado ou ausência no histórico nunca provam
que uma tentativa não foi enviada.

Os testes destes helpers são offline e sintéticos. Eles verificam tipos,
projeção, contexto, limites, casing, timezone e ausência de dados privados; não
representam novas operações nativas.
