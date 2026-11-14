# Supervisor realtime

`_realtime.RealtimeSupervisor(context, transport_factory=..., reconcile=...)`
possui um leitor por conexão. O construtor é offline; `start()` espera a primeira
sincronização de consultas dentro de `connection_timeout`. O contexto deve conter
sessão válida e conta TEST confirmada. O módulo não faz login, seleciona conta,
adquire prova ou publica ordens. O transporte padrão usa o pool HTTP do contexto.
Testes podem fornecer uma factory que crie uma nova instância por reconexão.

## Sincronização e confirmação

Cada conexão incrementa `context.generation`, recebe abertura SockJS `o`, envia
CONNECT STOMP 1.2 e valida CONNECTED. Um único leitor alimenta os codecs
incrementais SockJS/STOMP e despacha as respostas. As inscrições são recriadas em:

- `/user/topic/TEST`;
- `/user/topic/execute`;
- `/topic/notifications:{accountId}:TEST`;
- `/user/topic/order-ready`;
- `/user/topic/resume-ready`.

Cada SUBSCRIBE tem ID e receipt novos. A inscrição só é confirmada pelo RECEIPT
correlacionado; publicar SUBSCRIBE não basta. O header
`x-account-session-generation` recebe a geração local em texto. O nome do header
foi observado, mas essa política de valor e a rejeição pelo servidor de valores
antigos não foram homologadas. O SDK isola a geração local independentemente de
qualquer garantia do servidor.

O probe resume-ready envia `{nonce}` e exige resposta no mesmo destino/inscrição
com nonce igual. O probe order-ready envia `{}` e exige JSON no topo com
`event="order_channel_ready"` e `serverTime` numérico em milissegundos de epoch.
Esses contratos foram verificados separadamente por conexão Python de consulta
em 2026-11-14. O order-ready **não devolve nonce**: sua correlação é limitada a
destino, inscrição, geração e um único probe pendente. Duplicatas atrasadas na
mesma conexão não recebem uma garantia inexistente de correlação por identidade.

O timestamp order-ready alimenta `supervisor.broker_clock`, medindo monotônico
antes do probe e após a resposta; RTT/2 representa a incerteza. Nenhum outro
formato de evento é tratado como fonte de tempo sem contrato verificado. A
precisão precisa caber no budget e a amostra permanecer no TTL. Consulte
[broker-clock.md](broker-clock.md) para a política completa e os limites do prazo.

Após confirmação de inscrições, resume-ready e relógio utilizável, o estado chega
a READY para consultas. `is_connected` continua representando STOMP. READY não
substitui os requisitos de `orders_ready`: sem prova disponível, journal protegido
e reconciliação comprovada, ordens permanecem indisponíveis. Um callback `reconcile`
opcional deve retornar `True` apenas após classificação autoritativa das lacunas;
sem callback o supervisor mantém `reconciliation_ready=False`.

## Leitor, destinos e filas

MESSAGE só é despachado se ID de inscrição e destino correspondem à conexão
atual. Geração wire divergente, quando presente, é ignorada. Eventos da geração
anterior não entram nas filas atuais. RECEIPT e mensagens de handshake têm
waiters limitados por timeout e são removidos em falha/cleanup; RECEIPT não prova
aceitação de ordem.

`receive_event()` fornece a fila interna de eventos de domínio.
`listen(destination)` oferece um iterador assíncrono local, com fila própria por
consumidor, sem competir com a fila central. Ele exige destino já inscrito; não
inventa inscrições de mercado. `ReceivedEvent` carrega destino, body textual e
geração, omitindo destino e body do repr. Serviços devem projetar somente campos
permitidos antes de expor esses dados; o envelope interno não é um modelo público
de conta ou ordem.

Todas as filas têm capacidade `event_queue_size`. Overflow sinaliza `event_gap`,
retira `reconciliation_ready`, muda o estado para SYNCING e produz erro tipado nos
consumidores. Se houver callback, inicia reconciliação sem bloquear o leitor.
Somente resultado autoritativo positivo permite limpar as filas antigas e a
lacuna. Sem esse resultado, não há descarte silencioso acompanhado de prontidão.

## Heartbeat e recuperação

O cliente oferece `5000,5000`. Os intervalos efetivos seguem o máximo entre
capacidades/desejos em cada direção do CONNECTED STOMP; zero desabilita a direção
correspondente. Tráfego recebido, inclusive heartbeat SockJS ou STOMP, renova o
lease. Quando negociado, silêncio superior a 1,5 vezes o intervalo de entrada
invalida a conexão. A margem é uma política local de tolerância, não um SLO.
Heartbeat de saída é enviado somente após o intervalo ocioso negociado.

Um monitor verifica leases em intervalos limitados a um segundo, respeitando
intervalos menores quando necessários. A renovação de relógio começa antes do
TTL e ocorre em tarefa separada; falta de resposta não bloqueia a detecção de
silêncio. A integração deve consultar `broker_clock.ready` no snapshot/preflight
para verificar a validade no próprio instante da decisão, além do monitor.

Falha de rede limpa conexão, relógio e prontidão, passa a RECOVERING e refaz
negociação/inscrições. A primeira tentativa espera `retry_initial_delay`; falhas
consecutivas usam backoff exponencial e jitter positivo, limitados por
`retry_max_delay`. Uma conexão previamente sincronizada reinicia essa sequência.
Espera sempre positiva evita busy loop. Autenticação recusada ou expirada passa
a AUTH_REQUIRED e interrompe retries: o supervisor não contorna desafio nem faz
login em loop. ERROR STOMP desconhecido é falha de protocolo, sem inferir uma
categoria de autenticação pelo texto privado do servidor.

## Encerramento

`stop()` é terminal e idempotente. Ele retira prontidão, cancela leitor, monitor,
setup, probes, reconciliação e backoff, fecha o transporte, drena filas e libera
consumidores pendentes. Cancelar um waiter de stop não abandona a tarefa de
cleanup compartilhada. Cancelamento ou timeout de start também limpa recursos.
Nenhuma reconexão começa após encerramento explícito.

Os testes deste componente usam transportes sintéticos e não são homologação
nativa. O registro de consulta nativa, duração, reconexão e limites permanece no
relatório correspondente; o funcionamento de consulta não libera envio de ordens.
