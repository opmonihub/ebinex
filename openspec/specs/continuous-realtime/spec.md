# continuous-realtime Specification

## Purpose

Manter o canal de tempo real sincronizado e observável enquanto o consumidor
aguarda sinais, recuperando falhas sem confundir conexão aberta com prontidão.

## Requirements

### Requirement: Verified SockJS and STOMP framing

The SDK SHALL negociar SockJS/STOMP e processar abertura, mensagens, heartbeat,
fechamento, erros e confirmações conforme os contratos verificados, tolerando
fragmentação e múltiplos frames sem misturar mensagens de domínio.

#### Scenario: Fragmented and concatenated messages
- **WHEN** o transporte entrega envelopes ou frames divididos ou concatenados, incluindo UTF-8
- **THEN** o SDK reconstrói mensagens respeitando content-length em bytes e escaping aplicável
- **AND** mensagens inválidas geram falha explícita, sem produzir eventos de ordem inventados

### Requirement: Negotiated liveness and continuous recovery

The SDK SHALL manter a conexão em segundo plano com heartbeat negociado e
detecção de silêncio. Após queda recuperável SHALL tentar restabelecimento
rápido e depois backoff limitado com jitter, até desconexão explícita ou estado
que exija intervenção, sem refazer login a cada sinal.

#### Scenario: Socket silently stops receiving
- **WHEN** expira o prazo de liveness negociado sem tráfego suficiente
- **THEN** a conexão deixa de estar pronta e inicia recuperação supervisionada
- **AND** nenhum envio usa o socket considerado inválido

#### Scenario: Reconnection succeeds
- **WHEN** uma nova negociação é concluída com autenticação válida
- **THEN** o SDK restaura inscrições e sincroniza o contexto antes de declarar prontidão
- **AND** não promete reproduzir a latência de um episódio observado no navegador

### Requirement: Readiness is explicit and scoped

The SDK SHALL expor estado e motivos de prontidão sem segredos. Prontidão de
ordens SHALL exigir TEST confirmado, autenticação válida, liveness, relógio
confiável, inscrições/handshake confirmados e classificação das tentativas
pendentes de reconciliação. Token presente ou STOMP aberto SHALL NOT bastar.

#### Scenario: Connected but not synchronized
- **WHEN** STOMP está conectado mas faltam confirmação do canal, relógio ou reconciliação
- **THEN** o snapshot distingue conexão de prontidão e informa os requisitos ausentes
- **AND** sinais aguardam somente dentro do próprio prazo

#### Scenario: Browser chart is unavailable
- **WHEN** não existe navegador ou gráfico associado ao cliente Python
- **THEN** a prontidão depende dos contratos de rede e dados do SDK
- **AND** não depende de estado visual de iframe ou gráfico

### Requirement: Generation isolation and bounded delivery

The SDK SHALL isolar eventos por conexão e contexto de conta, limitar buffers e
informar perdas. Overflow ou perda de eventos de ordens SHALL retirar prontidão
e provocar reconciliação em vez de descartar silenciosamente resultados.

#### Scenario: An event arrives from an old generation
- **WHEN** uma mensagem atrasada pertence à conexão ou conta anterior
- **THEN** ela não altera saldo, ordem ou prontidão do contexto atual

#### Scenario: Consumer cannot keep up
- **WHEN** o buffer limitado de eventos de ordem não consegue preservar mensagens
- **THEN** o SDK informa a lacuna, retira prontidão e consulta estado autoritativo
- **AND** crescimento de memória não continua sem limite

### Requirement: Server clock freshness

The SDK SHALL manter estimativa de tempo do broker com idade e incerteza,
usando tempo monotônico para esperas. Relógio ausente, vencido ou fora do
orçamento SHALL impedir entradas que dependam da vela.

#### Scenario: Wall clock jumps during recovery
- **WHEN** o relógio de parede muda enquanto um sinal aguarda prontidão
- **THEN** o prazo monotônico não é prolongado
- **AND** uma estimativa de broker inválida exige nova sincronização antes de envio

### Requirement: Lifecycle closes resources

The SDK SHALL encerrar leitores, heartbeats, esperas e transportes ao desconectar
ou cancelar inicialização, inclusive após falha parcial. Reconexão SHALL NOT
reiniciar depois de uma desconexão explícita.

#### Scenario: Disconnect during backoff
- **WHEN** o consumidor desconecta enquanto o supervisor espera nova tentativa
- **THEN** a espera é cancelada e os recursos são fechados
- **AND** nenhuma nova conexão é iniciada pelo supervisor encerrado
