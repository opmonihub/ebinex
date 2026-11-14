# Design

## Context

Ver a motivação em [proposal.md](proposal.md). A fachada atual cria serviços que
recebem apenas configuração; os transportes são contratos e os codecs, login,
consultas e ordens ainda não estão implementados. `is_connected` apenas verifica
a presença de `_session`, insuficiente para representar um canal operacional.
Não há persistência nem testes reais de integração. A arquitetura separa domínio,
I/O e enquadramento e mantém o runtime independente de navegador.

A base versionada é `docs/protocol/catalog.json` e a mudança anterior
`archive/2026-11-14-catalog-ebinex-protocol`, agora sincronizada à spec principal
`protocol-catalog`. Novas observações desta sessão, coletadas no navegador
em 2026-11-14, precisam ser incorporadas ao catálogo durante apply:

| Observação | Limite da evidência |
| --- | --- |
| Inventário de 37 ativos; seis elegíveis OPTION/M1: IDXUSDT, BTCUSDX, MEMXUSDT, ETHUSDX, CRXUSDT e SOLUSDX | Fotografia temporal; não é uma allowlist permanente |
| Ativos, payout e regra de doji variam entre coletas | Reconsultar configuração; não fixar regra de liquidação |
| CONNECTED STOMP 1.2 com heartbeat 5000/5000; retomada limpa em aproximadamente 3,7 s até order-ready | Um episódio no navegador, sem garantia de latência ou Python |
| Inscrições restauradas, handshake resume-ready e eventos em mais de um destino | Valores privados não foram retidos; não é fixture de frames completos |
| Histórico precisa de filtros explícitos; páginas de dois registros sem sobreposição na amostra | Não prova limites máximos, snapshot consistente ou todos os casos de paginação |
| Candles CRXUSDT/M1 em ordem crescente, extremos inclusivos e limit=2 trazendo os primeiros registros na amostra | Não generalizar outros limites, ativos ou timeframes |
| Quatro operações recentes do usuário, todas TEST/M1, com clientOrderID; duas em ativos diferentes na mesma vela | Projeção de histórico; não comprova o envelope original de envio |

O bundle observado permaneceu `index-CSzZS2o4.js`, SHA-256 UTF-8
`4cf1311e6d4074ab55181a7c179c0d6d991dc4a600b5eac9f3e44f1d354ab1f8`.
Ausência de erro na interface não resolve autenticação nativa,
`interactionProof` ou envio ambíguo. Falha local ao reiniciar o browser de coleta
também não constitui evidência de expiração de autenticação no servidor.

## Goals / Non-Goals

**Goals:** oferecer uma sessão Python reutilizável, pronta enquanto aguarda
sinais, com recuperação supervisionada, vínculo explícito à conta TEST e
execução limitada ao prazo da vela original. Possibilitar auditoria de cada
tentativa sem registrar segredos e sem repetir uma ordem ambígua.

**Non-Goals:** garantir disponibilidade ininterrupta, contornar desafios de
autenticação, garantir execução exatamente uma vez no servidor, implementar HA
entre processos ou um receptor de sinais. Esta entrega prepara o uso futuro em
Linux, sem implantar serviços na VPS. A lista de métodos fora do recorte permanece
explícita na cobertura, com `FeatureNotImplementedError` quando aplicável.

## Decisions

### 1. Abordagem nativa com marcos de viabilidade

A direção acordada é um núcleo Python nativo com conexão contínua e recuperação
breve dentro do prazo. Login a cada sinal tem custo e variabilidade incompatíveis
com esse fluxo. Manter um navegador como dependência de produção acrescentaria
estado externo e contrariaria a arquitetura; ele continua sendo ferramenta de
investigação. Descartar todo sinal ao primeiro instante de desconexão deixaria
de aproveitar uma recuperação ainda útil.

Antes de liberar envio, três marcos exigem evidência própria:

1. Autenticar pelo transporte Python e validar identidade/conta TEST.
2. Validar autorização nativa TEST pelo contrato observado: sessão autenticada,
   conta confirmada e habilitação explícita `enable_test_orders`, sem depender
   de telemetria do navegador. A ordem nativa de 2026-11-14 foi aceita sem o campo
   `interactionProof` e confirmada por identidade, histórico e agenda. Após esse
   resultado, o usuário pediu concluir o SDK e ajustar os pontos necessários.
   Esta decisão substitui o requisito anterior de adquirir uma prova de interação
   por um contrato nativo TEST observado. Não fabrica prova nem afirma suporte
   oficial, dispensa universal ou suporte REAL. Mudança/desafio do servidor falha
   explicitamente; não há fallback para extrair provas ou simular interação.
3. Demonstrar correlação e consulta autoritativa de uma tentativa, incluindo a
   política de resultado inconclusivo quando a API não permite confirmação.

As tarefas de ordens dependem desses marcos. Consulta, codecs e recuperação podem
avançar independentemente; a mudança não será declarada integralmente concluída
enquanto a homologação nativa de ordens não ocorrer. Um impedimento técnico fica
registrado, sem substituir a entrega por funcionamento na interface. Perguntas
globais do catálogo serão discriminadas por TEST/OPTION/M1; REAL e retrações não
precisam ser executados para encerrar esse recorte.

### 2. Um contexto compartilhado, com proprietário único

`EbinexClient` será dono de um contexto interno compartilhado pelos serviços:
sessão, pool HTTP, supervisor de conexão, dispatcher de eventos, relógio do
servidor, conta/generation e registro de tentativas. Serviços continuam traduzindo
domínio; transportes só fazem I/O; `protocols/` só enquadra SockJS/STOMP. Não
transportar regras de ordens para o transporte ou referências de UI para o runtime.

Um leitor por WebSocket despacha respostas e eventos; correlações têm timeout e
remoção garantida. Buffers são limitados. Fluxo de mercado pode indicar lacuna e
recarregar candles, mas eventos de ordens não são descartados silenciosamente:
overflow remove prontidão e exige reconciliação. Eventos de conexão/conta antiga
são ignorados por generation. Troca de conta é serializada e rejeitada durante
tentativas em andamento; o contexto deixa de estar pronto antes da mudança.

A v1 admite um processo proprietário de cada armazenamento de sessão/tentativas,
com lock exclusivo e erro de ocupação. Vários clientes independentes não recebem
garantia de deduplicação distribuída.

### 3. Sessão persistente opcional e protegida

O consumidor configura explicitamente o armazenamento e fornece a chave por um
provedor de segredos externo ao diretório dos dados. Usar criptografia autenticada
de biblioteca consolidada; a seleção do algoritmo/formato suportado e dependência
será documentada e travada no lock durante implementação. Não criar criptografia
própria. Mesmo armazenamento protege sessão e registro de tentativas, com
namespaces distintos e writes atômicos/versionados. Nunca persistir a senha.

Vincular conteúdo autenticado à identidade opaca, conta, ambiente, versão e
validade, com expiração quando conhecida. Em Linux, diretório privado e arquivos
0600; em Windows, verificar ACL privada equivalente. Permissão insegura, chave
ausente/incorreta, corrupção e versão desconhecida falham com erro tipado, sem
fallback em texto puro. Chave não acompanha o arquivo. `.gitignore`, exemplos e
logs devem cobrir os novos caminhos sem expor nomes pessoais.

Na inicialização, restaurar e validar a sessão no servidor, confirmar TEST e só
depois iniciar prontidão. Se inválida, invalidar material de autenticação e fazer
login apenas quando credenciais/provedor explicitamente configurados permitirem.
Renovação só usa mecanismo efetivamente validado; caso contrário, novo login
controlado. CAPTCHA/2FA produzem estado de intervenção necessária, sem loop.

`disconnect()` encerra tarefas e sockets, preservando a sessão válida quando a
persistência foi ativada. Invalidação local explícita apaga autenticação, mas
preserva tentativas não resolvidas. Logout remoto só é oferecido se seu contrato
for verificado; não inventar endpoint nem alegar revogação após apagar arquivo.
Expurgar o registro de tentativas requer ação separada e explícita. Persistir o
token é opt-in; registrar tentativas duravelmente é obrigatório para enviar ordens.
São opções separadas: consultas/realtime funcionam sem armazenamento, mas
`orders_ready=False` informa a ausência do journal protegido. Não há modo de envio
com journal apenas em memória nesta versão. Uma chave perdida ou journal
irrecuperável exige intervenção, sem iniciar novo namespace para repetir sinais.

### 4. Supervisor e prontidão são contratos diferentes de token presente

Supervisor mantém estados `DISCONNECTED`, `CONNECTING`, `SYNCING`, `READY`,
`RECOVERING`, `AUTH_REQUIRED` e `CLOSED`. `is_connected` passa a indicar transporte
STOMP estabelecido, com a alteração semântica documentada; não autoriza ordens.
Um snapshot público imutável expõe estado, motivo, generation, conta TEST,
heartbeat, relógio, inscrições e prontidão de ordens, sem dados privados.

`connect()` retorna após autenticação TEST e sincronização básica de consultas e
realtime; pode concluir com `orders_ready=False` por falta de journal ou mecanismo
de autorização habilitado. Assim consultas são homologáveis antes de ordens.
Prontidão global de ordens exige opt-in TEST, sessão/conta válidas e journal;
`proof_available` continua falso no contrato sem prova e não é fabricado para
liberar prontidão. Falhas de inicialização têm timeout configurado
e cleanup. Após conectado, quedas são
recuperadas em segundo plano até `disconnect()`, desafio de autenticação ou erro
definitivo. Primeira tentativa rápida, backoff limitado com jitter nas seguintes,
limites de autenticação e nenhum busy loop. Cancelamento encerra prontamente
esperas, leitores, heartbeats e pool HTTP, inclusive em falha parcial de startup.

Implementar `/ws/info`, criação do caminho SockJS e CONNECT/CONNECTED conforme
contrato verificado. Não fixar heartbeat só por constante do bundle: negociar
direções conforme STOMP, monitorar ausência de tráfego e renovar leases. Restaurar
inscrições da conta TEST, execução, mercado relevante e handshake de prontidão;
READINESS requer confirmação, não apenas envio de SUBSCRIBE. Reconciliar lacunas
de ordens antes de liberar novos envios. Um iframe/gráfico não participa do critério.

Negociação, parser e dispatcher devem tratar frames fragmentados/concatenados,
UTF-8 e content-length em bytes, escaping e exceções de CONNECT/CONNECTED, close,
heartbeat, ERROR, RECEIPT e envelopes SockJS. Fixtures documentais atuais não
substituem fixtures de parser; exemplos sintéticos serão identificados como tais.

### 5. Relógio, configuração e caminho rápido

Sincronizar tempo do broker por mensagens verificadas, medindo amostra, RTT e
incerteza. Usar relógio monotônico para esperas e deadlines; um salto no relógio
de parede não deve prolongar um sinal. Relógio ausente, desatualizado ou com
incerteza acima do orçamento remove prontidão. TTLs, margens e limites de fila
são configuração validada e aparecem nos exemplos, sem promessa de latência fixa.

Consultar lista de contas/saldo TEST, inventário e `configModes` atual; suportar
list_assets/get_asset/get_timeframes e candles/stream M1 necessários à execução.
Normalizar ordenação/limites de candles apenas após validar os parâmetros no
servidor. Traduzir números por `Decimal`, timestamps por datas com fuso e estado
desconhecido por erro/evento explícito, sem inventar resultado.

Em condições normais, o sinal usa contexto já autenticado e caches dentro da
validade, sem login, reconexão ou inventário completo por entrada. Prefetch/refresh
ocorre em segundo plano; estado vencido bloqueia até atualização dentro do prazo.
Preço e autorização só são usados segundo contexto e validade verificados.
Não há prova de interação no contrato nativo TEST observado; nenhum material de
navegador é pré-gerado ou reutilizado. DEFAULT_COIN do servidor fornece o asset
do wire (USDT observado); USD no modelo de saldo é rótulo de apresentação, sem
conversão monetária implícita.

### 6. Contrato temporal aditivo e fila limitada

Preservar `OrderRequest` e acrescentar contexto opcional keyword-only a
`orders.place(request, *, timing=None)`. Proposta de modelo público `OrderTiming`:
`signal_id` opaco e não vazio, `entry_at` com fuso e alinhado a M1, `valid_until`
opcional. `entry_at` é o início da vela pretendida no broker, não hora de envio.
Mapear CALL/PUT para BULL/BEAR explicitamente, após verificar o envelope ativo.

Com timing explícito, o recorte v1 aceita a próxima vela M1 no instante de
recebimento e mantém esse alvo fixo. Sem timing, deriva uma única próxima vela a
partir do relógio confiável e gera identidade interna; isso preserva a chamada
existente, mas consumidores de sinais devem fornecer identidade estável. Rejeitar
alvos passados, desalinhados ou além desse horizonte; não agendar sinais de longo
prazo. Essa limitação é uma escolha inicial desta proposta.

Escolha conservadora inicial: janela fecha 5 s antes de `entry_at`, como na UI
observada; é política do SDK, não fato sobre rejeição do servidor. Deadline é o
menor entre esse fechamento e `valid_until`, descontando orçamento positivo de
transporte e incerteza do relógio. Não permitir diminuir os 5 s nesta v1 sem nova
validação. O orçamento será configurável e medido na homologação, não presumido
a partir dos 3,7 s de uma reconexão do navegador.

Fila limitada guarda sinais apenas enquanto o canal se recupera e o deadline
permite. Ao ficar pronto, revalidar conta/generation, ativo, saldo, autorização e prazo
imediatamente antes de iniciar I/O. Expiração, cancelamento ou erro anterior ao
marco durável de dispatch resulta em estado definitivo `NOT_SENT`, com motivo
tipado; nunca mover o alvo para outra vela. Sinais não enviados não são reproduzidos automaticamente
após reinício. Alterações de configuração/conta invalidam a elegibilidade anterior.

### 7. Tentativas duráveis e execução sem repetição ambígua

`signal_id` é chave no namespace identidade/conta/TEST. Repetição com payload
igual retorna a tentativa existente ou acompanha seu resultado; payload divergente
é conflito. Um único envio concorre por chave, inclusive em ativos diferentes.
Cada tentativa recebe `clientOrderID` estável, salvo com hash canônico dos campos
da ordem/alvo antes de qualquer publicação. IDs privados ficam somente no
armazenamento protegido; logs usam correlação local redigida.

Persistir intenção, alvo, contexto, estado e correlação antes de publicar; marcar
`DISPATCHING` duravelmente antes de escrever bytes. Se não for possível confirmar
que nada foi enviado após esse marco, usar `UNKNOWN`/`OrderSubmissionUnknownError`.
Timeout, cancelamento ou queda depois desse ponto não autorizam novo envio. Crash
com `DISPATCHING` também vira desconhecido após restart. A janela de crash anterior
à escrita pode produzir falso desconhecido; é um custo aceito para evitar duplicata.

`place` retorna Order após confirmação autoritativa de aceitação, normalmente
PENDING; não equiparar RECEIPT STOMP com ordem aceita. Modelos acrescentam
clientOrderID e tempos agendados opcionais, preservando campos atuais. Dispatcher
atualiza PENDING → OPEN → resultado terminal sem regressão por mensagem duplicada
ou fora de ordem; não presume WIN/LOSE a partir de preço ou payout. `wait_result`
usa broker order ID e recupera histórico se perder eventos.

O envelope observado não comprova que o servidor aceite uma vela-alvo explícita.
O cutoff limita o início de envio local, sem garantir a hora de recepção/aceitação
no servidor. Conferir `candleStartTime` e duração M1 autoritativos contra o alvo
fixado, incluindo-os no marco de viabilidade do envelope. Se houver divergência,
persistir separadamente alvo pretendido e horário efetivamente aceito, preservar
a ordem criada e retornar erro tipado de agenda divergente com referência segura
à ordem para acompanhamento. Se a aceitação for conhecida mas faltar horário
autoritativo, classificar agenda não verificada e consultar estado, sem alegar
sucesso da agenda. Esses casos retiram prontidão até ressincronização de relógio,
contexto e diagnóstico do canal; não são `NOT_SENT`, não disparam cancelamento
automático e não autorizam retry. `get`/`wait_result` acompanham a ordem real mesmo
quando `place` sinaliza essa falha. Não reescrever o alvo original para esconder
aceitação na vela errada.

Reconciliar via eventos e histórico filtrado/paginado, verificando conta e IDs;
`orders.get` pode usar essa consulta autoritativa, sem inventar GET por ID. Não
correlacionar só por ativo/valor/horário; histórico legado sem clientOrderID pode
ser inconclusivo. Paginação tem limites de tempo/páginas e detecta repetição.
Ausência em uma busca não prova que não houve envio. Resultado inconclusivo mantém
tentativa desconhecida e impede republicar a mesma identidade. Durante recuperação,
reconciliação de desconhecidos deve terminar em classificação confirmada ou
inconclusiva explícita antes da prontidão; a política não promete exatamente uma
execução no servidor. Novos sinais independentes podem prosseguir após essa
classificação; a mesma identidade continua bloqueada.

### 8. Segurança, compatibilidade e observabilidade

Nunca carregar `.env` automaticamente nem usar localStorage/cookies do navegador.
`SecretStr`, repr seguro, validação sem eco de inputs e filtros de logs cobrem
URLs autenticadas, headers, mensagens, erros HTTP e falhas criptográficas.
Projetar campos permitidos em vez de copiar `raw` com email/IP ou token; a mesma
regra vale para evidências, relatórios e exceções.

Estender modelos e assinatura de `place` de modo aditivo. Documentar a semântica
nova de `is_connected` e validações de execução (OPTION/M1, TEST e investimento
inteiro positivo); manter Decimal para dinheiro. O modelo genérico pode continuar
representando valores fracionários históricos, rejeitados no preflight de envio.
Métodos fora do recorte, inclusive streams não verificados, ficam explicitamente
pendentes. Não retornar coleções vazias para esconder integração ausente.

Métricas sem segredos: tempo de restore/login, prontidão, reconexão, amostra de
relógio, deadline restante, dispatch/ack e liquidação; contadores de sinais
expirados, recusados, desconhecidos e reconciliados. Separar latência do SDK de
espera deliberada PENDING até a vela. Medir p50/p95 quando houver amostra suficiente,
reportando tamanho da amostra, sem impor SLO fictício.

## Risks / Trade-offs

- [Contrato nativo TEST pode mudar] → Usar opt-in explícito, validar contexto e
  falhar diante de novos desafios; aceitação sem prova em uma amostra não garante
  comportamento universal, não autoriza REAL nem fabricação de telemetria.
- [Token expira, é revogado ou exige desafio] → Invalidar prontidão imediatamente,
  renovar/reautenticar pelo contrato validado ou solicitar intervenção explícita.
- [Deadline conservador perde oportunidades válidas] → Priorizar a vela correta;
  medir orçamento e manter a janela observada até nova evidência.
- [Queda após publicação gera resultado desconhecido] → Registro durável e
  reconciliação por IDs; nunca retry automático da ordem.
- [Histórico muda durante paginação ou omite correlação] → Busca limitada com
  deduplicação; reportar inconclusivo em vez de inferir ausência.
- [Estado persistido é roubado ou perde sua chave] → Criptografia autenticada,
  permissões privadas e chave externa; perda da chave impede restauração e exige
  investigação manual das tentativas antes de repetir sinais.
- [Conexão aparenta estar viva mas dados estão velhos] → Leases separados para
  heartbeat, relógio, configuração e confirmação do canal.
- [Dependência do contrato reversamente observado] → Proveniência/versionamento,
  falhas tipadas e verificações nativas por fase; mudança inesperada remove prontidão.

## Migration Plan

1. Incorporar evidências sanitizadas e comprovar os marcos; ampliar contratos e
   testes sem apagar limitações atuais nem alterar o arquivo da mudança anterior.
2. Implementar consultas e realtime, depois persistência/retomada e execução
   dependente dos marcos. Atualizar exemplos offline para não fazer I/O implícito.
3. Validar contratos com transportes falsos; executar as verificações do AGENTS.md
   e catálogo. Não usar fixtures documentais como frames observados completos.
4. Homologar Python em TEST: primeiro consultas, depois roteiro manual de ordens
   com limites explícitos de quantidade/valor, prazo e ambiente. Testes reais de
   consulta exigem opt-in e marcador integration; suíte padrão nunca envia ordens.
5. Como escolha inicial de avaliação, manter uma sessão nativa por pelo menos
   60 minutos, observar recuperação e restore após restart; separar renovação
   natural observada de expiração simulada em teste. Sem ordens abertas, exercitar
   queda limpa; falhas no ponto de publicação são verificadas offline antes de
   eventual experimento demo autorizado e limitado.
6. Executar cenário equivalente em ambiente Linux antes de declarar o modo VPS
   homologado. Entregar instruções de chave/arquivos/lifecycle, sem criar serviço
   ou implantar host nesta mudança.

Rollback desativa a integração e encerra os transportes. Preservar o journal
protegido de ordens pendentes/desconhecidas para reconciliação; não removê-lo nem
republicar entradas ao retornar a uma versão anterior. Formato desconhecido falha
fechado. A habilitação continua explícita, sem REAL.

## Open Questions

- Ajustar TTLs e orçamento de transporte com as medições nativas, mantendo as
  regras normativas de prazo e falha fechada. São parâmetros de implementação,
  não autorização para executar sinal vencido.
- Definir a janela adicional de observação de renovação natural conforme a
  validade real retornada pelo servidor. Não declarar esse caso validado apenas
  porque o teste de 60 minutos terminou.
