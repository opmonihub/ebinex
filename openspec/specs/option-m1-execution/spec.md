# option-m1-execution Specification

## Purpose

Executar e acompanhar ordens TEST/OPTION/M1 para a vela indicada pelo consumidor,
com prazo explícito, identidade estável e proteção contra repetição ambígua.

## Requirements

### Requirement: Dynamic eligibility and preflight

The SDK SHALL consultar contas, saldo e configuração atual dos ativos, oferecendo
inventário, timeframes e candles/stream M1 necessários ao recorte. Envio SHALL
exigir TEST, OPTION/M1 elegível e investimento Decimal inteiro positivo dentro
dos limites verificados. Valores inteiros SHALL ser descritos como política do SDK.

#### Scenario: Asset configuration changes
- **WHEN** um ativo antes elegível está inativo ou sua configuração está vencida
- **THEN** o envio espera atualização dentro do prazo ou falha sem publicar
- **AND** a lista de seis ativos observada na investigação não funciona como allowlist permanente

#### Scenario: Unsupported request
- **WHEN** uma entrada usa REAL, outro modo/timeframe, investimento fracionário ou limites inválidos
- **THEN** a validação de execução rejeita a entrada antes de I/O de envio
- **AND** valores fracionários históricos continuam representáveis nos modelos monetários

### Requirement: Required native authorization and journal

The SDK SHALL enviar ordens somente com autenticação nativa, conta TEST
confirmada, opt-in `enable_test_orders` e registro durável protegido disponíveis.
O contrato TEST observado e confirmado por histórico SHALL omitir interactionProof,
sem fabricar telemetria ou extrair/reutilizar material do navegador. O relatório
SHALL distinguir esse contrato experimental validado de suporte oficial ou REAL.

#### Scenario: Read-only connection without execution prerequisites
- **WHEN** login e realtime funcionam mas faltam opt-in nativo TEST ou journal protegido
- **THEN** consultas podem funcionar com prontidão de ordens falsa e motivo explícito
- **AND** place falha antes de publicar, sem usar journal apenas em memória

#### Scenario: Verified TEST native session authorizes dispatch
- **WHEN** opt-in TEST, sessão, conta, journal, prontidão e preflight estão válidos
- **THEN** place pode publicar o contrato nativo observado sem interactionProof
- **AND** proof_available não é falsificado para indicar uma prova inexistente
- **AND** desafio novo ou contrato não reconhecido não dispara fallback de navegador

### Requirement: Fixed target candle and additive timing

The SDK SHALL aceitar contexto temporal opcional com identidade de sinal, início
de vela com fuso alinhado a M1 e validade opcional. O alvo SHALL ser a próxima
vela no recebimento, permanecer fixo e nunca ser transferido. Sem contexto,
SHALL derivar uma única próxima vela pelo relógio confiável e gerar identidade.

#### Scenario: Existing call without timing
- **WHEN** o consumidor usa a assinatura existente sem contexto temporal
- **THEN** o alvo é fixado uma vez no recebimento e uma identidade interna é criada
- **AND** não é necessária alteração na construção de OrderRequest

#### Scenario: Invalid target
- **WHEN** entry_at é passado, sem fuso, desalinhado ou posterior à próxima vela M1
- **THEN** o SDK rejeita a entrada sem agendar outra vela

### Requirement: Conservative dispatch deadline

The SDK SHALL fechar a janela ao menos 5 s antes da vela, como política local.
O deadline SHALL respeitar também a validade do sinal, descontar orçamento
positivo de transporte/incerteza e ser controlado por relógio monotônico.
Nenhuma publicação SHALL começar após esse deadline.

#### Scenario: Signal arrives near the boundary
- **WHEN** o prazo calculado já terminou apesar de a vela ainda não ter começado
- **THEN** o sinal termina como NOT_SENT com motivo de expiração
- **AND** a UI observada não é apresentada como prova da janela de rejeição do servidor

### Requirement: Bounded recovery wait and warm execution

The SDK SHALL manter autenticação e contexto atualizados em segundo plano.
Um sinal sem prontidão SHALL aguardar recuperação em fila limitada apenas até
seu deadline. Antes de iniciar envio SHALL revalidar prazo, contexto, elegibilidade
e autorização, sem refazer login ou inventário completo por entrada quando válidos.

#### Scenario: Brief recovery still leaves time
- **WHEN** o canal se recupera e o sinal ainda atende ao deadline e preflight
- **THEN** o SDK pode enviar a ordem para o alvo original
- **AND** não descarta o sinal apenas porque houve desconexão breve

#### Scenario: Recovery is too slow or queue is full
- **WHEN** o deadline vence ou não há capacidade na fila
- **THEN** a entrada termina sem envio com motivo tipado
- **AND** não é transferida para outra vela nem reproduzida após reinício

### Requirement: Serialized bounded submission transactions

The SDK SHALL serializar preparo e publicação até o aceite autoritativo por
cliente, mantendo filas limitadas, prazo e alvo originais de cada chamada.
Liquidações SHALL poder continuar concorrentes após os aceites.

#### Scenario: Independent concurrent calls
- **WHEN** chamadas independentes entram juntas na fila
- **THEN** a próxima publicação aguarda o aceite autoritativo da anterior
- **AND** revalida prontidão, prazo e cotação antes de publicar
- **AND** prazo vencido ou cancelamento na fila preserva NOT_SENT sem nova vela

#### Scenario: Earlier queued dispatch becomes ambiguous
- **WHEN** uma publicação fica UNKNOWN ou sua agenda aceita não é verificável
- **THEN** chamadas já enfileiradas terminam NOT_SENT sem publicação
- **AND** identidades antigas não são reenviadas; sinais independentes posteriores conservam a política existente

#### Scenario: Journal fails while another call is admitted
- **WHEN** uma leitura ou gravação de journal falha, inclusive no cancelamento
- **THEN** o cliente bloqueia novas publicações, inclusive das chamadas já admitidas
- **AND** recuperação automática não reabre execução nesse cliente

### Requirement: Stable signal identity and durable attempts

The SDK SHALL registrar identidade da tentativa, clientOrderID, alvo, contexto
e payload canônico antes da publicação, com exclusão concorrente por sinal/conta.
Repetição idêntica SHALL acompanhar a tentativa existente; payload divergente
para a mesma identidade SHALL gerar conflito sem segundo envio.

#### Scenario: Concurrent duplicate callers
- **WHEN** duas chamadas usam o mesmo sinal e payload na mesma conta TEST
- **THEN** há no máximo uma tentativa de publicação
- **AND** ambas observam a tentativa/resultado existente

#### Scenario: Same identity with different intent
- **WHEN** outra chamada altera ativo, direção, valor ou alvo da identidade existente
- **THEN** o SDK informa conflito antes de qualquer nova publicação

### Requirement: Ambiguous submission is not retried

The SDK SHALL marcar duravelmente o início de dispatch antes de escrever bytes.
Falha após esse marco sem confirmação autoritativa SHALL produzir resultado
desconhecido, preservado após restart. SHALL NOT republicar automaticamente a
mesma tentativa nem trocar sua identidade para tentar novamente.

#### Scenario: Timeout or cancellation during dispatch
- **WHEN** a conexão cai, o timeout vence ou a chamada é cancelada após o marco de dispatch
- **THEN** o SDK informa ambiguidade e mantém dados suficientes para reconciliação
- **AND** não interpreta ausência de ack como rejeição ou autorização para retry

#### Scenario: Process restarts during dispatch
- **WHEN** o journal contém tentativa em dispatch sem aceitação/rejeição confirmada
- **THEN** ela é tratada como desconhecida e reconciliada sem reenvio
- **AND** sinais que ainda não haviam sido enviados não são reproduzidos automaticamente

### Requirement: Authoritative acceptance and lifecycle

The SDK SHALL distinguir confirmação de transporte, aceitação PENDING, abertura
OPEN e liquidação autoritativa. SHALL correlacionar por IDs e contexto de conta,
preservando tempos e valores recebidos, sem inferir resultado por preço ou payout.

#### Scenario: Accepted order waits for the candle
- **WHEN** o broker confirma uma ordem PENDING para a vela seguinte
- **THEN** place retorna aceitação PENDING sem afirmar que a operação está OPEN
- **AND** confirmação de transporte isolada não é considerada aceitação

#### Scenario: Overlapping orders and out-of-order events
- **WHEN** ordens em ativos diferentes compartilham a vela ou chegam eventos repetidos/atrasados
- **THEN** cada ordem mantém correlação própria e não regride de estado terminal
- **AND** wait_result entrega o resultado autoritativo da identidade solicitada

### Requirement: Accepted schedule matches the intended candle

The SDK SHALL comparar início e duração autoritativos da ordem aceita com o
alvo original. Agenda divergente ou não verificável SHALL preservar a ordem
real, emitir erro tipado e suspender prontidão até ressincronização. SHALL NOT
classificar aceitação como NOT_SENT, reenviar ou cancelar automaticamente.

#### Scenario: Broker accepts a different candle
- **WHEN** o horário aceito difere do alvo pretendido apesar do envio dentro do deadline local
- **THEN** o SDK registra ambos os horários e informa falha da agenda com referência segura à ordem
- **AND** get/wait_result continuam acompanhando a ordem efetivamente criada sem nova publicação
- **AND** o cutoff local não é apresentado como garantia de recepção tempestiva pelo servidor

#### Scenario: Acceptance has no authoritative schedule
- **WHEN** a ordem foi aceita mas o início/duração ainda não podem ser confirmados
- **THEN** a agenda é classificada como não verificada e consultada sem alegar sucesso do alvo
- **AND** o alvo original não é reescrito para coincidir com a resposta posterior

### Requirement: Bounded authoritative reconciliation

The SDK SHALL reconciliar por eventos ou histórico filtrado/paginado, validando
conta e correlação. Buscas SHALL ser limitadas e deduplicadas. Falta de resultado
ou de clientOrderID SHALL permanecer inconclusiva quando não houver outra chave
autoritativa; ausência na busca SHALL NOT provar que nada foi enviado.

#### Scenario: Lost event is recovered from history
- **WHEN** histórico autoritativo contém a correlação exata da tentativa na conta TEST
- **THEN** get/wait_result recuperam a ordem e seu estado sem inventar endpoint por ID

#### Scenario: Search remains inconclusive
- **WHEN** acabam os limites da busca ou registros legados não permitem correlação inequívoca
- **THEN** a tentativa permanece desconhecida com motivo explícito e sua republicação bloqueada
- **AND** após classificação da lacuna, sinais com identidades independentes podem prosseguir

### Requirement: Expanded execution requires a native contract

The SDK SHALL liberar execução além de OPTION/M1 somente quando o ativo,
modalidade, timeframe, payload, autorização e reconciliação tiverem evidência
nativa própria no ambiente TEST.

#### Scenario: M5 or M15 is configured but not homologated
- **WHEN** o inventário mostra M5 ou M15 disponíveis para OPTION
- **THEN** consultas de candles podem usar o timeframe observado
- **AND** `place` continua recusando o timeframe até a homologação do payload e agenda

#### Scenario: Retraction lacks an active native contract
- **WHEN** RETRACTION_DURATION ou RETRACTION_ENDTIME aparece INACTIVE ou sem payload confirmado
- **THEN** a modalidade permanece consultável como descoberta
- **AND** nenhuma ordem é publicada para ela

### Requirement: Existing execution safety applies to every expansion

The SDK SHALL reutilizar conta TEST, journal durável, deadline, identidade
estável, reconciliação exata e proibição de retry para qualquer novo modo ou
timeframe liberado posteriormente.

#### Scenario: New mode has an ambiguous dispatch
- **WHEN** uma publicação homologada para novo modo perde confirmação após DISPATCHING
- **THEN** a tentativa fica UNKNOWN e bloqueia sua própria identidade
- **AND** uma nova vela ou identidade não é escolhida automaticamente
