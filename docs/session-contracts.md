# Contratos de sessão e execução

Os contratos desta etapa são aditivos. Construir `EbinexClient` e os serviços não
abre conexões nem lê arquivos de sessão ou chaves. Os parâmetros opcionais
`http`, `websocket`, `websocket_factory`, `clock`, `auth_store` e `journal` permitem
fornecer dependências
explícitas; todos os serviços do cliente recebem o mesmo contexto interno. O
transporte HTTP padrão é criado somente no primeiro uso. O SDK não carrega `.env`.
`accounts.select` só permite TEST, recusa tentativas ativas/não resolvidas e valida
o journal de destino antes de trocar conta e geração. Se houver cancelamento após
iniciada a gravação protegida, termina o commit coerente antes de propagar o
cancelamento; reconsulte a conta selecionada. Invalidação concorrente durante a
gravação remove autenticação e exige nova validação, preservando os journals.
`websocket_factory` produz um transporte novo por tentativa de conexão; não pode
ser combinado com `websocket`. Uma instância única injetada não substitui uma
factory quando a recuperação exige outro transporte.

`is_connected` significa conexão STOMP estabelecida. Um token presente ou login
HTTP bem sucedido não tornam essa propriedade verdadeira. `readiness` retorna um
snapshot imutável com estado, generation, requisitos satisfeitos e motivos seguros.
O snapshot omite identidade e IDs privados. `orders_ready` exige simultaneamente
autenticação válida, conta TEST, STOMP, heartbeat, relógio, inscrições, handshake,
reconciliação, journal protegido disponível, autorização nativa e estado READY.
`ClientConfig(enable_test_orders=True)` habilita o opt-in TEST; o padrão é falso.
`authorization_ready` exige esse opt-in, configuração TEST, sessão não expirada
com token não vazio, conta TEST confirmada e contexto não fechado. Não significa
que os demais requisitos estejam prontos. `proof_available` não é falsificado:
permanece como compatibilidade, e o motivo legado `proof_unavailable` significa
autorização indisponível quando nenhum dos dois campos está satisfeito.
Nenhum desses mecanismos é presumido pelo construtor.

`connect()` restaura ou autentica com validação de identidade/TEST, carrega o
inventário e inicia o supervisor realtime. O retorno confirma a sincronização
implementada do canal de consultas; o snapshot continua mostrando os requisitos
ausentes para ordens. O supervisor possui leitor único, negocia heartbeat, acompanha
silêncio/relógio e tenta reconexão com backoff limitado e jitter. Não refaz login
a cada sinal nem promete disponibilidade sem interrupção.

`orders.place(request, *, timing=None)` está implementado para TEST/OPTION/M1
com opt-in, autorização válida e journal protegido. O contrato experimental
omite `interactionProof`; não há prova fictícia ou extraída de navegador.
RECEIPT STOMP não comprova aceite. A integração final e a homologação nativa
da API pública foram homologadas em TEST/OPTION/M1, com os limites descritos no relatório. O
[teste nativo de uma ordem](protocol/native-sdk-demo-order-report.json) usou
transporte de baixo nível,
com `public_orders_place_used=False`, e confirmou aceite, agenda, liquidação
e histórico por identidade exata. Essa amostra sustenta o recorte TEST observado,
sem demonstrar suporte oficial, universal ou REAL.

O [stream M1](market-candles.md) usa o destino e envelope nativos confirmados,
inscrições compartilhadas com receipts e filas próprias por consumidor. Um leitor
único mantém o isolamento entre mercado e ordens. Erro, desconexão ou lacuna
encerram o iterador; não há replay nem preenchimento automático.

A [observação de consultas de uma hora](protocol/native-sdk-session-60min-report.json)
concluiu 3600,030 segundos, com 719 amostras READY e sem indisponibilidade amostrada,
lacunas de amostragem ou mudança de geração. Enviou zero ordens e manteve
`orders_ready=False`; não homologou execução ou stream de candles por uma hora.
Não observou renovação natural de token. A restauração em outra instância daquele
relatório ocorreu no mesmo processo. A [validação Linux](linux-validation.md)
já executou o baseline de armazenamento/restauração sintética e o snapshot final
integrado, com 791 testes offline aprovados. Isso não homologa sessão ou execução
nativa na corretora por Linux. A matriz de cobertura preserva os limites
independentemente do sucesso dos testes offline.

## Modelos públicos

`OrderTiming(signal_id=..., entry_at=..., valid_until=...)` preserva uma identidade
opaca não vazia, exige fuso e normaliza o alvo para UTC com alinhamento M1 exato.
O alvo representa início da vela, sem agendar ou enviar por si só. `valid_until`
é opcional e normalizado para UTC; a política temporal usa o menor prazo aplicável.
A seleção da próxima vela, cutoff e deadline monotônico pertencem à política
temporal interna, e não à construção deste modelo. Construir modelos não habilita
envio: o preflight e o publisher verificam os requisitos efetivos.

`OrderCorrelation` vincula `signal_id`, `client_order_id` e generation. `Order`
aceita opcionalmente correlação, `client_order_id`, `intended_entry_at`,
`accepted_entry_at` e `accepted_duration` em segundos. As construções anteriores
continuam válidas; investimentos históricos permanecem `Decimal`, inclusive
fracionários. Validações adicionais de envio pertencem ao preflight.

IDs de conta, ordem e correlação, dados de perfil, segredos e `raw` não aparecem
no repr dos modelos envolvidos. Serialização explícita ainda serve ao consumidor
e pode conter IDs; ela não deve ser usada como log. `BrokerClockEstimate` expressa
amostra com fuso, instante monotônico e incerteza finita; o supervisor verifica
idade e orçamento antes de sustentar prontidão do relógio. Saltos do relógio de
parede não devem prolongar deadlines já ancorados no tempo monotônico.

`OrderDeadlineError`, `OrderConflictError`, `StorageError`, `StorageBusyError` e
`InterventionRequiredError` distinguem falhas sem inferir aceite. Os erros
`OrderScheduleMismatchError` e `OrderScheduleUnverifiedError` preservam a ordem
real em `.order` e usam mensagem segura. Não autorizam retry da ordem.
`OrderSubmissionUnknownError` identifica ausência de confirmação autoritativa
após um dispatch possível; não deve ser interpretado como NOT_SENT.

## Execução e identidade durável

O coordenador fixa o alvo uma vez e não transfere o sinal para outra vela.
Sem `timing`, deriva a próxima vela pelo relógio confiável e cria uma identidade;
com `timing`, preserva a identidade fornecida. A janela fecha ao menos cinco
segundos antes do alvo, descontando incerteza e orçamento de transporte, por
deadline monotônico. Investimento inteiro positivo é política do SDK. Preço
de envio vem da amostra atual validada; `request.price` fornecido pelo consumidor
não é aceito neste recorte. O asset de wire verificado é USDT, lido de
`/parameters`, sem usar o rótulo USD de apresentação do saldo como asset.

Intenção, client ID e alvo são persistidos. DISPATCHING durável e sua leitura de
confirmação precedem bytes. Sinais idênticos compartilham a tentativa; alteração
da intenção para a mesma identidade gera conflito. Espera por recuperação é
limitada pelo deadline e por `max_pending_signals`. Conta, sessão, geração,
prontidão e prazo são revalidados antes da publicação supervisionada.

Cancelamento, perda de conexão ou timeout após o marco de dispatch preservam
ambiguidade sem republicação. Reinício reconcilia tentativas por IDs exatos e
histórico limitado; ausência no histórico permanece inconclusiva. Identidades
inconclusivas ficam bloqueadas, sem obrigar sinais independentes a repetir o
passado. Eventos PENDING/OPEN/terminais são distintos e resultado terminal não
deve regredir. Agenda divergente ou não verificável preserva a ordem criada e
retira prontidão para ressincronização.

## Configuração e armazenamento

`auth_persistence=AuthPersistenceConfig(enabled=True, storage=...)` é opt-in e
exige configuração de armazenamento. `order_journal=OrderJournalConfig(storage=...)`
é separado: persistir autenticação não habilita ordens. Consultas podem funcionar
sem store; ausência do journal produz `journal_unavailable`. Somente um journal
protegido, durável e com propriedade exclusiva pode reportar `available=True` no
contrato interno. O store protegido está implementado; fornecer caminhos não cria
arquivos no construtor nem prova disponibilidade. O primeiro uso verifica chave,
permissões, integridade e posse exclusiva. Não há fallback automático em memória
para viabilizar publicação de ordens.

`ProtectedStorageConfig(data_directory=..., key_file=...)` exige chave externa ao
diretório de dados. A configuração faz validação lexical sem I/O; o store também
valida caminhos resolvidos, links, permissões, formato autenticado/versionado e
lock entre processos. Configurações iguais de autenticação e journal compartilham
um único proprietário. Consulte [armazenamento protegido](protected-storage.md)
para gestão da chave, limites, backup e recuperação.

`auth.restore()` lê a sessão e confirma identidade em `/users` e conta TEST em
`/users/listAccounts` antes de publicá-la no contexto. `auth.authenticate()` tenta
restaurar primeiro; credenciais explícitas permitem um único login quando não há
sessão utilizável. Chave incorreta ou corrupção não acionam esse fallback.
Expiração/revogação/divergência retiram autenticação e prontidão; invalidação local
preserva journal. `auth.logout()` continua pendente por falta de contrato de
revogação remota verificado.

Desconectar interrompe refresh, supervisor e transportes, limpa a sessão em memória
e libera stores próprios sem apagar autenticação válida ou tentativas. A limpeza
é drenada durante cancelamento, inclusive repetido. Startup parcial libera os
recursos já adquiridos. Instâncias fechadas não são reabertas.

TTLs `asset_cache_ttl`, `balance_cache_ttl` e `clock_sample_ttl`, os budgets
`clock_uncertainty_budget` e `transport_budget`, filas `max_pending_signals` e
`event_queue_size` e limites de retry são positivos e finitos. Tempos são segundos.
`entry_cutoff` não aceita menos de 5 segundos. `retry_initial_delay` não pode
exceder `retry_max_delay`; `retry_jitter` é uma fração em (0, 1].
`auth_retry_limit` é um inteiro positivo. Esses parâmetros limitam mecanismos
implementados. `max_pending_signals` limita tentativas concorrentes; a presença
de `balance_cache_ttl` não promete cache de saldo: o preflight consulta o saldo
confirmado. Não há retry automático de ordens ambíguas nem promessa
de latência. Conta REAL permanece fora do recorte de execução.

