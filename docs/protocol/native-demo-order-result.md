# Resultado nativo: uma ordem experimental TEST

Em 2026-11-14, o diagnóstico nativo delimitado enviou uma ordem
**TEST/BTCUSDX/OPTION/M1/BULL, investimento 1**, omitindo `interactionProof`.
O [relatório da execução](native-sdk-demo-order-report.json) registra aceitação,
estado terminal **LOSE**, correspondência exata de identidade no histórico e
agenda confirmada: entrada **11:27:00 UTC**, término **11:28:00 UTC**.
O coordenador observou código de saída zero.

Isso muda a conclusão experimental: **o servidor aceitou esta ordem TEST sem o
campo `interactionProof` nesta execução**. Não se deve continuar apresentando a
prova como exigência de servidor universal já demonstrada. Sua presença no
frontend e sua ausência nos projetos históricos eram insuficientes para decidir
isso; agora há uma observação positiva nativa no recorte testado.

## Caminho executado e revisão independente

O helper [native_demo_order_probe.py](../../tools/native_demo_order_probe.py)
usou autenticação, conexão, codecs SockJS/STOMP, transporte WebSocket,
armazenamento protegido e consultas de histórico deste SDK. Publicou diretamente
pelo transporte do pacote em um caminho diagnóstico separado. O campo
`public_orders_place_used=false` é essencial: **não foi uma chamada a
`client.orders.place()`**. Esse método público permanece levantando
`FeatureNotImplementedError`; `orders_ready` não foi habilitado pelo experimento.
Não houve execução do código de ebinexpy/bexa nem envio pela interface.

A revisão desta frente leu somente os relatórios sanitizados e a implementação.
Não fez login, ordem adicional, leitura de dados/chaves privados ou inspeção de
tokens/provas. A revisão do helper conferiu:

- Um único ponto de publicação, sem loop de replay, com os limites fixos da CLI.
- Journal INTENDED e DISPATCHING gravados; DISPATCHING relido e comparado
  integralmente antes dos bytes, seguido de preflight final.
- UNKNOWN após retorno ou falha do transporte, até correspondência positiva;
  qualquer registro anterior bloqueia nova publicação nesse armazenamento.
- Correlação por `clientOrderId`, conta, intenção e broker ID, sem tratar
  RECEIPT, proximidade temporal ou símbolo isolado como aceitação.
- Confirmação terminal pelo histórico e agenda verificada antes de
  `native_test_confirmed=true`; histórico atrasado não regride estado terminal,
  e terminais divergentes são tratados como conflito.

Os testes dirigidos executados independentemente nesta frente terminaram com
**30 passed**. Eles são offline e não contam como evidência do servidor.

O coordenador informou uma inspeção local adicional do armazenamento protegido:
uma entrada, estado TERMINAL, broker ID presente, investimento 1, alvo aceito
igual ao pretendido, duração 60 segundos e repetição bloqueada. Esses são
resultados booleanos de uma verificação do coordenador; esta revisão não abriu
o armazenamento privado nem republicou seu conteúdo. A fixture preserva essa
distinção de proveniência.

## As duas interrupções anteriores não enviaram ordens

| Relatório sanitizado | Resultado antes da publicação |
| --- | --- |
| [Preflight 1](native-sdk-demo-preflight-report.json), 11:20:40 UTC | `ProbeBlocked/default_coin_unconfirmed`, `transport_send_invoked=false`, sem aceitação ou terminal. |
| [Preflight 2](native-sdk-demo-preflight-report-2.json), 11:23:35 UTC | Mesmo bloqueio e transporte não invocado. |

O coordenador verificou ausência de entradas de tentativa após os bloqueios,
sem imprimir IDs ou material privado. A
[projeção dos parâmetros](native-parameters-schema-report.json) também registra
`orders_sent=0` e `journal_entries=0` na coleta intermediária. Assim, os dois
preflights não são duas ordens anteriores ou repetições de um envio ambíguo.
O limite efetivo do experimento permaneceu uma publicação de ordem.

A resposta de `/parameters` é uma lista de registros `key`/`value`, com um único
`DEFAULT_COIN` de valor **USDT**. O helper inicialmente esperava outra forma e,
depois, restringia indevidamente o valor a USD. A evidência nativa corrigiu
esses pressupostos antes da publicação.

Há também dois contratos diferentes: `AccountService.balance()` projeta
`defaultCoinBalance` sem conversão e usa **USD como rótulo de apresentação**;
`DEFAULT_COIN` determina o **asset USDT do payload**. O helper agora verifica
saldo suficiente da mesma conta e usa o parâmetro observado no payload,
sem impor igualdade entre os dois rótulos nem inventar conversão cambial.
O resultado registra `wire_asset_usdt=true` e
`balance_label_is_wire_asset=false`.

## Conclusão operacional e marco 8.2

Há evidência de **viabilidade experimental de uma ordem nativa sem prova nesse
contexto TEST**, com liquidação e agenda verificadas. A omissão integral do
campo foi uma hipótese testada; não foi fabricada prova ou telemetria nem
extraído material do navegador. O resultado observado é LOSE recebido do broker,
sem inferência local por preço.

Esse resultado não estabelece suporte oficial, dispensa universal de prova,
comportamento REAL, idempotência, validade de sessões futuras ou tolerância a
todos os cenários de reconexão. Não identifica vínculo, TTL ou uso único de
`interactionProof`, porque nenhuma prova foi adquirida ou enviada.

O marco **8.2 permanece aberto no design vigente**: exige aquisição nativa
suportada de autorização, que este experimento de omissão não implementou.
Isso é uma pendência do contrato aprovado e da API de produção, não evidência
de que o servidor tenha rejeitado esta operação por ausência de prova.
Uma revisão futura do design deve partir da aceitação observada e definir o
contrato nativo de execução a oferecer. Timing, journal, prontidão, correlação,
cancelamento e retomada precisam ser integrados à API pública e validados em
seus próprios marcos; a execução isolada não conclui essa integração.

Os relatórios anteriores sobre ausência de contrato, método externo e políticas
devem ser lidos como fotografias anteriores a este experimento. Em particular,
uma afirmação geral de “nenhuma ordem Python enviada” passa a ser histórica:
agora existe uma ordem pelo transporte nativo do SDK, mantendo-se verdadeira a
afirmação de que `orders.place()` público não foi homologado.

A [projeção documental](../../tests/fixtures/protocol/native-demo-order-result.json)
registra as fontes, hashes e limites. Não é captura de frames nem fixture de parser.
