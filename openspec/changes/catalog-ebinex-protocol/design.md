# Design

## Context

Ver `proposal.md` para a motivação. Foram lidos `docs/architecture.md`, o roadmap,
os serviços, modelos, transportes, protocolos e testes existentes. A fachada
continua sem I/O implementado; `connect` não comprova sessão e os métodos
pendentes levantam `FeatureNotImplementedError`. Não existem specs principais.

A investigação de 2026-11-13, em `America/Sao_Paulo`, combinou DevTools, fontes
públicas e ações explicitamente autorizadas na demo. Os timestamps de rede em
UTC pertencem a 2026-11-14; isso não representa outra sessão de coleta.

O navegador integrado do Paseo permitiu inspeção programática e consultas, mas
seu iframe `Financial Chart` ficou vazio, sem widget. O estado observado era
`transportConnected=true`, `orderChannelReady=true`, `chartReady=false`,
`chartLoadState=loading`. No Chrome controlado por `agent-browser`, o mesmo cliente
carregou o gráfico e chegou a `HEALTHY`. Essa comparação delimita uma limitação
do ambiente de coleta; não foi alterado o código da plataforma.

## Goals / Non-Goals

**Goals:**

- Tornar cada conclusão auditável por origem, instante, escopo e afirmação.
- Catalogar o que os métodos atuais do SDK precisam, incluindo lacunas concretas.
- Preservar a diferença entre transporte conectado, canal pronto e dados prontos.
- Registrar o comportamento observado na demo sem generalizar para REAL,
  outras modalidades ou um cliente Python independente.

**Non-Goals:**

- Implementar integrações do SDK nesta mudança ou corrigir o site da corretora.
- Reproduzir persistência de cookies, telemetria, workers de desenho ou UI no SDK.
- Produzir meios de contornar CAPTCHA, 2FA ou provas de interação.
- Usar testes automáticos para criar ordens, inclusive de demonstração.

## Decisions

### 1. Coleta híbrida com ferramentas, com sanitização na origem

Alternativas consideradas:

| Abordagem | Vantagem | Limitação |
| --- | --- | --- |
| Somente DevTools por interface | Aproveita a sessão já aberta | Inspeção lenta, frames difíceis de correlacionar e risco de expor headers |
| Somente leitura dos bundles | Descobre rotas, enums e caminhos alternativos rapidamente | Inclui código legado, exemplos e caminhos que podem não estar ativos |
| Fonte pública + observação estruturada da demo | Relaciona intenção do cliente ao comportamento efetivo | Exige sessão autorizada e registra apenas os cenários exercitados |

A terceira abordagem foi adotada após o pedido explícito de testar a demo.
`browser_evaluate` do Paseo leu os bundles; `agent-browser` controlou o Chrome e
permitiu operar a interface com gráfico funcional. Não foi possível anexar ao
Brave já aberto, pois ele não oferecia conexão de depuração. Nenhuma sessão foi
copiada entre navegadores.

O observador temporário de HTTP/STOMP armazenou somente projeções sanitizadas:
nomes de campos, tipos, enums, cotações públicas, valores nominais e horários das
ordens demo, destinos normalizados e IDs substituídos por aliases estáveis.
Não foram exportados HARs autenticados,
headers de autorização, valores de cookies, credenciais ou provas de interação.
Um alias deve preservar relações entre envio, confirmação e histórico; substituir
todos os IDs pelo mesmo texto perderia essa evidência.

Os exemplos desta investigação são projeções de tráfego, não fixtures brutas
capazes de validar automaticamente o parser. O catálogo final deve indicar isso.

### 2. Manifesto verificável fora do runtime

Na fase apply, criar:

```text
docs/protocol/
  README.md
  catalog.json
  catalog.schema.json
  coverage.md
  capture-workflow.md
tests/fixtures/protocol/
  README.md
  ... evidências sanitizadas com proveniência ...
tools/validate_protocol_catalog.py
tests/unit/test_protocol_catalog.py
```

Usar JSON como fonte estruturada. O verificador pode utilizar Pydantic já
declarado no projeto e gerar o JSON Schema correspondente, evitando uma segunda
implementação divergente do mesmo esquema e novas dependências no SDK. O código
de coleta não integra `src/ebinex_sdk/` nem se torna dependência de execução.

Estrutura prevista:

- `schema_version`, `sources`, `http_contracts`, `realtime_contracts`,
  `application_events`, `sdk_coverage` e `open_questions`.
- Por contrato: ID estável, propósito, escopo, identidade de rota/destino,
  esquemas de entrada/saída/erro, efeitos, correlação, fontes e perguntas abertas.
- Por afirmação: `observed-traffic`, `public-client`, `inference` ou `unknown`;
  data com fuso, versão/hash e escopo `browser-demo`, `browser-read-only` ou
  `source-only`. Validação pelo Python é uma dimensão independente.
- Status de validação e `ready_for_integration` separados. Referências sem captura
  não viram contratos prontos só porque o arquivo JSON é válido.

Identidade HTTP: origem + verbo + caminho parametrizado + escopo de conta.
Parâmetros e variantes ficam dentro do contrato. Identidade STOMP: comando,
direção, template de destino e escopo; `SEND` e `SUBSCRIBE` no mesmo destino
constituem interações diferentes.

### 3. Catálogo inicial HTTP

Base observada: `https://api.ebinex.com`. `T` significa tráfego/ação observada,
`F` referência estática no cliente público e `L` lacuna. Essas letras não atestam
compatibilidade do SDK. As rotas de navegação `/login`, `/profile` e
`/orders_center_trade` não são endpoints da API.

| Contrato | Entrada/uso | Evidência e limite atual |
| --- | --- | --- |
| `POST /auth/login` | `email`, `password`, `code2fa`, `keepLoggedIn`, `captchaCode`; cliente espera `token` e `accounts` | F para o wire; T para login pela UI. Payload/resposta de autenticação não foram gravados |
| `GET /users/listAccounts` | Contas, ambientes, papel e `defaultCoinBalance` | T/200 em TEST; valores e identificadores privados removidos |
| `GET /users` | Perfil | F e observação no DevTools; não guardar dados pessoais |
| `GET /orders/availableSymbols` | Lista completa e `configModes` | T/200; 37 ativos no instante registrado |
| `GET /users/favoritesSymbols` | Preferências de ativos | T/200; não confundir com lista operável |
| `GET /dataProvider/aggregatedTrades` | `symbol`, `candleTimeFrame`, `from`, `to`, `limit` | T/200 com BTCUSDX/M5; requisição usa milissegundos. Inclusão dos limites e paginação completa pendentes |
| `GET /orders/getBrokerTimestamp` | `symbol` | F; retorno esperado numérico. Não confundir com evento de relógio já observado |
| `GET /parameters` | Configurações gerais | T/200; não assumir chaves imutáveis ou que substituem `configModes` |
| `GET /orders` | `candleTimeFrames`, `symbols`, `statuses`, `page`, `size` | T/200 em TEST; array de histórico. A ordem demo foi localizada pelo mesmo `clientOrderId` |
| `GET /report/operationFilters` | Filtros do histórico, com conta esperada | F; captura desse endpoint pendente |
| `GET /orders/{orderId}/candlesComposition` | `beforeCandlesCount`, `afterCandlesCount` | F; auxiliar, não comprova endpoint de consulta individual de ordem |
| `POST /orders` | Caminho alternativo presente no bundle da sala | F; o envio observado nesta sessão foi STOMP. Não adotar REST como caminho ativo presumido |
| `POST /orders/{orderId}/cancel` | Cancelamento alternativo | F; não foi executado; SDK atual não expõe `cancel` |
| `GET /bank/balanceComplete` | Referência a atualização de saldo | F; necessidade para `accounts.balance` ainda a confirmar |
| Seleção de conta | Estado local e header `accountId` | F + T para troca de contexto/subscriptions; nenhum endpoint dedicado de seleção foi comprovado |
| Logout e consulta individual | Limpeza/revogação; busca por ID | L para contrato remoto; não inventar `/auth/logout` ou `GET /orders/{id}` |

O cliente público injeta `Authorization: Bearer <redacted>` e `accountId` conforme
o escopo, e possui verificações de conta esperada e geração da sessão. A presença
de headers no cliente não demonstra quais são obrigatórios no servidor; testar
omissões, se necessário, pertence a uma investigação de leitura específica.

Rotas adjacentes encontradas: famílias de notificações, gamificação,
championship, OAuth, cadastro/recuperação de senha, copy trading, cupons,
depósitos e exchange spot. Registrar sua existência e classificação sem ampliar
automaticamente o SDK. Algumas consultas auxiliares foram disparadas pelo próprio
site; não foram exercitados resgates, inscrições, depósitos ou saques.

### 4. Listagem de ativos e elegibilidade

Consulta em TEST às `2026-11-13T22:19:41.260-03:00`: 37 entradas e 9 elegíveis em
`OPTION`, pela regra observada no cliente e conferida nos dados:

```text
marketStatus == OPEN
AND configModes[mode] existe
AND configModes[mode].status == ACTIVE
```

| Símbolo do protocolo | Rótulo | Payout OPTION no instante |
| --- | --- | --- |
| IDXUSDT | IDX/USDT | 96 |
| BTCUSDX | BITCOIN | 90 |
| MEMXUSDT | MEMX/USDT | 96 |
| ETHUSDX | ETHEREUM | 90 |
| CRXUSDT | Crypto Index | 90 |
| SOLUSDX | SOLANA | 90 |
| XRPUSDX | RIPPLE | 90 |
| DOGEUSDX | DOGECOIN | 90 |
| BNBUSDX | BNB | 90 |

Esses valores são uma fotografia da coleta, não uma lista fixa. `BTCUSDT` estava
`OPEN`, porém sem modalidade ativa; o Bitcoin selecionável foi `BTCUSDX`.
`candleTimeFrames` retornou `M1`, `M5`, `M15` nos modos examinados. Em BTCUSDX,
`OPTION` estava ativo com `dojiResult=REFUND`; as retrações estavam inativas com
`dojiResult=LOSS`. Não foi provocado nem observado um doji.

`market.list_assets`, `get_asset` e `get_timeframes` deverão usar os símbolos e
configurações efetivos, preservando a distinção entre modalidade de operação e
resolução do gráfico. Essa é uma orientação de mapeamento futuro, não código
implementado por esta mudança.

### 5. Catálogo inicial SockJS/STOMP e eventos

Base do cliente: `https://ws.ebinex.com/ws`. O caminho negociado do transporte,
`/info`, fallbacks e respectivos parâmetros ainda precisam de captura específica;
não montar um URL `wss` apenas trocando o esquema da base SockJS.

| Destino | Interação | Evidência |
| --- | --- | --- |
| `/topic/graph:{symbol}:{timeframe}` | SUBSCRIBE; candles/preços | T, IDXUSDT/M1, BTCUSDX/M1 e BTCUSDX/M5 |
| `/topic/book:{environment}:{symbol}:{timeframe}` | SUBSCRIBE; livro | T em TEST; `book_orders` e `book_order` |
| `/user/topic/{environment}` | SUBSCRIBE; eventos privados da conta | T; saldo, relógio, histórico inicial e `single_user_order` |
| `/topic/notifications:{accountId}:{environment}` | SUBSCRIBE; notificações | T para a inscrição; accountId substituído por placeholder |
| `/user/topic/execute` | SUBSCRIBE + SEND | T para envio e resposta da ordem demo |
| `/user/topic/order-ready` | SUBSCRIBE + SEND; prontidão | T após reconexão: envio `{}`, resposta com `event=order_channel_ready` e `serverTime` |
| `/user/topic/resume-ready` | SUBSCRIBE + SEND; retomada | F; nonce/receipt previstos no cliente. Esse fluxo específico ainda não foi exercitado |

Mensagens de gráfico e usuário observadas usam
`{"data":{"event":"...","payload":...}}`, às vezes também `symbol` e
`candleTimeFrame` no objeto `data`. A confirmação inicial de execução foi um
objeto de ordem no topo do JSON, sem esse envelope. Não unificar os formatos à
força nem confundir o evento de livro com confirmação da própria ordem.

Eventos observados em TEST: `trade`, `ticker`, `candles_history`,
`broker_server_time`, `user_balance`, `book`, `book_orders`, `book_order` e
`single_user_order`. `candles_history` trouxe 351 itens no primeiro contexto
examinado. Candles usam `t/o/h/l/c/v`; ticks e datas públicas examinados são em
milissegundos. Valores de livro de terceiros foram substituídos por estrutura e
IDs anônimos.

Frames STOMP escapam `:` como `\c` nos headers. A sanitização/normalização deve
decodificar o escape antes de parametrizar o destino; caso contrário pode deixar
fragmentos de identificadores ou considerar duas inscrições equivalentes como
destinos diferentes. `UNSUBSCRIBE` foi observado em trocas de ativo/período.

O bundle principal contém outro cliente com heartbeat de 1 segundo. O provider
da sala configura 5 segundos e ciclo próprio de recuperação. Tratar as duas
referências separadamente. A sessão observou heartbeats e headers `heart-beat`,
mas os valores negociados não foram retidos; não promover constantes do cliente
a garantias do servidor.

### 6. Comportamento da ordem demo e recuperação

Antes da mutação foram conferidos: ambiente `TEST`, conta estável, `BTCUSDX`,
`OPTION`, `M1`, valor `1`, gráfico pronto, canal pronto e fase `HEALTHY`. O login
inicial deixou a conta REAL ativa; a existência de uma opção oculta chamada
"Conta Demo" não indicava a conta selecionada. A troca explícita para TEST
incrementou a geração da sessão de 0 para 1.

Na primeira coleta, um clique normal em COMPRAR originou um `SEND` de execução. Nenhuma
ordem real foi enviada e o botão/estado interno não foi alterado para habilitar
o envio. O teste de valor `0` apenas verificou a desabilitação da interface;
não demonstra validação de valor mínimo pelo servidor.

| Instante local em 2026-11-13 | Observação |
| --- | --- |
| 22:24:26.515 | SEND para `/user/topic/execute`; `clientOrderId` próprio, direção `BULL` |
| 22:24:26.637 | Confirmação no mesmo destino, novo ID da corretora e status `PENDING` |
| 22:24:26.786 | `single_user_order` em `/user/topic/TEST`, mesmos IDs, `PENDING` |
| 22:25:00.569 | `single_user_order` com `OPEN` |
| 22:26:00.790 | `single_user_order` com `WIN` |

Essa amostra começou na próxima vela e terminou na vela seguinte. A coleta
complementar abaixo examinou valores e janela M1; demais timeframes e modalidades
ainda exigem evidência própria. Compra da UI correspondeu a `BULL`; os mapeamentos
futuros de `Direction.CALL` e `Direction.PUT` devem ser explícitos.

Campos do SEND observados: `binaryOrderType`, `accountId`, `candleTimeFrame`,
`symbol`, `direction`, `invest`, `asset`, `interactionProof`, `candleEndTime`,
`price` e `clientOrderId`. `invest` saiu como string e voltou como número. A
confirmação trouxe datas como strings; eventos posteriores trouxeram números.
Não copiar um único formato para todos os canais. A prova foi gerada pelo fluxo
normal do site, não extraída nem fabricada; suporte equivalente sem navegador
permanece um requisito não resolvido para implementação do SDK.

A consulta de histórico em TEST retornou um array e confirmou a mesma ordem por
`clientOrderId`, com `WIN`. Registros anteriores desse histórico não tinham esse
campo; ele não pode ser obrigatório para todos os registros legados. A projeção
não reteve extrato, IP, email, saldo real ou identificadores originais.

Após a ordem estar terminal, foi fechado somente o socket observado, com código
1000. Às 22:27:22 houve novo CONNECT/CONNECTED, restauração das inscrições TEST,
probe `order-ready` e resposta `order_channel_ready`; o estado retornou a
`HEALTHY`. Esse teste não simulou falha durante um envio, não comprova idempotência
e não autoriza republicar ordens ambíguas.

### 6.1. Valores, janela de entrada e agendamento por vela

Coleta complementar em 2026-11-13, entre 22:44 e 22:49 (UTC-03:00), usando a interface normal
no Chrome, `TEST`, geração de conta 1, `OPTION`, `IDXUSDT` e `M1`. Os envios
ocorreram com valor `1`, gráfico/canal prontos e fase `HEALTHY`. Foram enviados
exatamente dois novos `SEND` de execução em TEST e zero em REAL. O primeiro
clique tentado com o aviso de cookies presente falhou na automação, sem SEND;
após fechar o aviso pela UI, houve um único envio dessa venda. Não houve repetição de ordem
com resultado ambíguo nem habilitação forçada de botões.

**Precisão do investimento na interface.** As entradas completas `1.5`, `2.5`,
`1,5` e `2.0` foram recusadas pelo campo controlado. `1.5` manteve o valor anterior
`1`; após preencher `2`, `2.5` e `1,5` mantiveram `2`; depois de restaurar `1`,
`2.0` manteve `1`. Portanto, o teste mostra rejeição do texto decimal, não
arredondamento ou truncamento. Nenhuma ordem decimal foi publicada.

O componente `Jy` do bundle da sala usa `qy` com regex de dígitos; o campo tem
`type=text` e `inputMode=numeric`. A confirmação também permite apenas dígitos.
A filtragem ocorre antes de `changeAmount`; isso explica por que preencher
`2.0` não altera `1`. O código compartilhado de alteração usa `Number`, porém
essa conversão não demonstra aceitação de decimais no caminho da interface.

Isso comprova uma restrição da UI inspecionada. Validação e mensagem de erro do
servidor para investimento fracionário continuam desconhecidas. Não generalizar
a restrição para saldos, lucros, taxas, preços ou todas as modalidades; preservar
`Decimal` no SDK. Os dois investimentos inteiros foram enviados como string
`"1"` e confirmados pelo servidor como número `1`.

**Bloqueio de entrada.** O store de relógio `bI` no cliente principal calcula,
para OPTION:

```text
T = duração do timeframe em milissegundos
próxima_virada = (floor(relógio_sincronizado / T) + 1) * T
bloqueado = próxima_virada - relógio_sincronizado <= 5000
```

Essa é uma referência de implementação do cliente, reforçada pela observação
de cinco ciclos M1 consecutivos. O observador amostrou a UI a cada 50 ms; o
próprio relógio do site atualiza o estado em intervalos próximos de um segundo.
Não há resolução experimental de 1 ms para o limiar.

| Ciclo local | Última amostra habilitada | Primeira bloqueada | Primeira liberada após a virada |
| --- | --- | --- | --- |
| 22:44 → 22:45 | 22:44:54.725 | 22:44:55.726 | 22:45:00.725 |
| 22:45 → 22:46 | 22:45:54.725 | 22:45:55.722 | 22:46:00.725 |
| 22:46 → 22:47 | 22:46:54.721 | 22:46:55.735 | 22:47:00.755 |
| 22:47 → 22:48 | 22:47:54.733 | 22:47:55.732 | 22:48:00.721 |
| 22:48 → 22:49 | 22:48:54.732 | 22:48:55.722 | 22:49:00.790 |

COMPRAR e VENDER mudaram juntos; gráfico pronto, `HEALTHY`, conta, símbolo e
valor permaneceram válidos. Na primeira transição, o último estado habilitado
tinha aproximadamente 5,497 s restantes no relógio sincronizado e o primeiro
bloqueado, 4,497 s. O contador visível passou de `00:05` para `00:04`; seu cálculo
usa `getDisplayServerTime`, enquanto o bloqueio usa `getLastServerTime`. Não
deduzir o limiar exato apenas do número inteiro mostrado na tela.

A interface foi observada bloqueada até a virada e liberada logo depois, no
próximo tick. Não foram enviados pedidos dentro do intervalo bloqueado: a regra
de rejeição, tolerância de rede e código de erro do servidor nesse intervalo
permanecem sem evidência. O limiar estático também abrange M5/M15, mas esses
limites não foram testados ao vivo nesta coleta.

**PENDING é aceitação com entrada agendada.** Os aliases abaixo são exclusivos
desta coleta complementar; não são IDs originais. Todos os horários são locais
de 2026-11-13, com fuso `-03:00`.

| Marco | `demo-sell-2` / BEAR | `demo-buy-3` / BULL |
| --- | --- | --- |
| SEND observado | 22:46:04.756 | 22:47:49.856 |
| `createdAtBrokerTime` informado | 22:46:04.701 | 22:47:49.800 |
| Confirmação PENDING no execute | 22:46:04.868 | 22:47:49.966 |
| Evento privado PENDING | 22:46:04.932 | 22:47:50.060 |
| `candleStartTime` agendado | 22:47:00.000 | 22:48:00.000 |
| Evento privado OPEN recebido | 22:47:00.598 | 22:48:00.871 |
| `candleEndTime` agendado | 22:48:00.000 | 22:49:00.000 |
| Evento terminal recebido | 22:48:00.551 / LOSE | 22:49:00.500 / WIN |

O segundo envio ocorreu com cerca de 10 s restantes e antes do bloqueio;
não foi um teste exatamente no limiar. Ambos aguardaram a próxima vela para
entrar, independentemente de o envio acontecer no início ou perto do fim da
vela corrente. A espera agendada, calculada pelos horários informados pela
corretora, foi 55,299 s e 10,200 s, respectivamente. Depois da entrada, ambas
tiveram uma vela M1 completa como período agendado de operação.

O helper `Uy` da sala calcula o alvo OPTION como
`floor(serverTime / T) * T + 2*T`, usando o relógio sincronizado. Os SEND e as
respostas M1 desta coleta são compatíveis com essa fórmula: início na próxima
virada e fim na seguinte. A implementação estática não comprova o contrato
universal do servidor, outros timeframes ou mudanças futuras.

`createdAtBrokerTime` e o recebimento local pertencem a relógios diferentes;
os valores próximos ou anteriores ao SEND observado não significam causalidade
invertida nem medição confiável de latência. Da mesma forma, os eventos OPEN e
terminais chegaram cerca de 0,5–0,9 s após o horário agendado; não substituir o
horário contratual pela chegada da mensagem.

No histórico `GET /orders`, filtrado por IDXUSDT/M1 e estados terminais, foram
localizadas as duas linhas pelos respectivos `createdAtBrokerTime`, símbolo e
direção, com WIN/LOSE e os mesmos horários agendados. Ambas possuíam
`clientOrderId`; nesta conferência a projeção não reteve seu valor original para
comparação direta. A correlação entre SEND e eventos ao vivo usou aliases
estáveis dos IDs. A sessão terminou em TEST/HEALTHY, com as duas ordens terminais;
os observadores foram removidos e o Chrome temporário foi fechado sem exportar
sessão ou credenciais.

### 7. Cobertura por operação atual do SDK

| Operação | Contratos/evidência necessários | Situação após a coleta |
| --- | --- | --- |
| `connect`, `is_connected` | Auth + SockJS/STOMP + prontidão | Login de navegador e reconexão demo observados; Python não validado |
| `disconnect`, `__aenter__`, `__aexit__` | Fechamento, limpeza, cancelamento de tarefas | Fechamento do socket observado; ciclo do SDK permanece scaffold |
| `auth.login` | POST login, expiração, erros, 2FA/captcha | Sucesso e rejeição pela UI; desafios e cliente Python pendentes |
| `auth.logout` | Limpeza e eventual revogação remota | Referência de limpeza no cliente; wire remoto não comprovado |
| `accounts.list` | GET listAccounts | Consulta demo observada; resposta inclui ambientes distintos |
| `accounts.select` | Conta ativa, geração, headers, subscriptions | Troca para TEST observada; não inventar endpoint de seleção |
| `accounts.balance` | Conta + `user_balance`; eventual consulta extra | Estruturas observadas, valores privados removidos |
| `accounts.profile` | GET users | Caminho observado; dados pessoais não usados como fixture |
| `market.list_assets`, `get_asset` | GET availableSymbols + elegibilidade por modo | Listagem e distinção BTCUSDX/BTCUSDT verificadas no navegador |
| `market.get_timeframes` | configModes[mode].candleTimeFrames | M1/M5/M15 observados na configuração examinada |
| `market.get_candles` | aggregatedTrades + limites/unidades | BTCUSDX/M5 observado; bordas/paginação pendentes |
| `market.stream_candles` | graph, trade, candles_history, cancelamento | Mensagens e trocas M1/M5 observadas |
| `market.stream_ticker` | ticker + escopo e ritmo do canal | Evento observado; contrato exato do stream ainda parcial |
| `market.stream_order_book` | book + snapshots/deltas | book, book_orders e book_order observados; semântica completa pendente |
| `orders.place` | SEND + prontidão + prova + correlação | Três ordens TEST/OPTION/M1 em BTCUSDX/IDXUSDT; BULL e BEAR observados; native Python bloqueado por contratos pendentes |
| `orders.get` | Lookup por ID ou reconciliação autorizada | Endpoint individual não comprovado; histórico correlacionado não equivale a lookup completo |
| `orders.wait_result` | single_user_order + estados terminais | PENDING/OPEN/WIN/LOSE e agendamento M1 observados; demais resultados e perdas de conexão pendentes |
| `orders.history` | GET orders + filtros/paginação/legados | Array e ordem atual confirmados; paginação completa pendente |

Todos os métodos continuam não implementados no runtime. As retrações estavam
inativas nos ativos examinados; não há evidência operacional dessas modalidades
nem de ordens REAL.

### 8. Validação e prontidão

O verificador futuro deve executar sem navegador, rede ou credenciais:

- Validar os modelos e a compatibilidade do JSON Schema gerado.
- Impedir IDs duplicados, referências ausentes, caminhos de fixture fora da área
  prevista, escopos indefinidos tratados como prontos e divergências materiais
  escondidas pela normalização.
- Conferir cobertura de todos os métodos existentes e variantes explicitamente
  previstas. Uma lacuna explícita é válida; não declarar prontidão por isso.
- Detectar valores sensíveis conhecidos e padrões de credenciais/PII; revisão
  humana de sanitização continua necessária. Nunca imprimir o valor rejeitado.
- `--require-ready <contract-id>` falha se o contrato solicitado não satisfizer
  os critérios de integração. A validação estrutural pode passar para um catálogo
  honesto e incompleto.

Exemplos sintéticos devem ter rótulo próprio. Fixtures derivadas de tráfego devem
reter origem, cenário e transformações de sanitização. Não persistir dumps inteiros
dos bundles: fontes públicas também podem conter conteúdo inadequado para fixture.

## Risks / Trade-offs

- [Código legado confundido com o caminho ativo] → Manter versões e evidências
  por afirmação; priorizar o SEND realmente observado sobre rotas alternativas.
- [Sessão inicia em REAL ou muda durante a coleta] → Verificar conta ativa e
  geração imediatamente antes de ações demo; não confiar em menus ocultos.
- [Prova de interação exigida no envio] → Registrar requisito e buscar mecanismo
  suportado antes de propor implementação nativa; nunca contornar a proteção.
- [Captura perde correlação ao anonimizar] → Aliases estáveis para contas, ordens,
  subscriptions e nonces; não expor valores originais.
- [Envelopes/datas/tipos monetários variam por canal] → Esquemas e fixtures por
  interação, `Decimal` no SDK e normalização explícita para datas com fuso.
- [Poucas ordens parecem cobrir todas as regras] → Limitar as conclusões a
  TEST/OPTION/M1 em BTCUSDX/IDXUSDT; preservar a distinção UI/servidor e deixar
  limiar exato no servidor, doji, outros timeframes e modalidades abertos.
- [Instrumentação altera o comportamento] → Wrappers temporários que encaminham
  chamadas sem modificar payloads; remover ao encerrar a coleta e documentar limites.
- [Dependência involuntária de navegador no SDK] → Ferramentas de investigação
  separadas de `src`; manter os contratos assíncronos atuais.

## Migration Plan

Esta fase só cria artefatos OpenSpec. Na aplicação futura, promover o catálogo
inicial para os arquivos documentais/estruturados, adicionar validação offline e
revisar as evidências sem efetuar novas mutações automaticamente. Atualizar
referências na documentação e executar as verificações do repositório.

Não há migração de sessão, banco ou API pública. Reverter a entrega futura remove
o catálogo e suas ferramentas sem mudar os métodos atuais do SDK.

## Open Questions

- Quais limites de requisição, códigos de erro, detalhes de expiração e desafios
  foram efetivamente habilitados para esta conta? Coletar somente quando ocorram
  em fluxos autorizados; não provocar bloqueios por tentativas repetidas.
- Quais caminhos SockJS são negociados e quais formatos/valores de heartbeat
  foram aceitos pelo servidor nesta versão? Falta captura específica segura.
- Como o fluxo suportado para um SDK nativo atende a `interactionProof`?
  Esse ponto bloqueia prontidão de ordens, não a conclusão do catálogo.
- Como são especificadas bordas temporais, limite/paginação de candles e
  reconciliação por ID/clientOrderId em caso de resultado ambíguo?
- O servidor exige investimento inteiro e aplica o mesmo bloqueio de 5 s?
  A UI filtra decimais e bloqueia esse intervalo; não houve requisição decimal
  ou dentro do bloqueio para observar rejeição/tolerância. M5/M15 permanecem
  referências estáticas quanto às regras temporais de execução.
- Quando retrações estiverem disponíveis, quais diferenças de payload, janela,
  erro e liquidação existem por modalidade? Permanecem fora das conclusões atuais.

### Fontes e versão da inspeção

Fontes primárias lidas via navegador, sem presumir documentação oficial da API:

- [Cliente principal](https://app.ebinex.com/assets/index-CSzZS2o4.js):
  SHA-256 do texto UTF-8 `4cf1311e6d4074ab55181a7c179c0d6d991dc4a600b5eac9f3e44f1d354ab1f8`.
- [Provider da sala](https://app.ebinex.com/assets/TraderoomProviders-Dg8YOCP8.js):
  SHA-256 do texto UTF-8 `811558b3f1d8107e37347f2e65fb9929821e846d5f7bcb71073ac12852ddd5c7`.
- [Sala e envio de ordens](https://app.ebinex.com/assets/TraderoomPage-DDq1Srcy.js).
- [Orquestrador de ordens](https://app.ebinex.com/assets/orderOrchestrator-CQ85QlzK.js).
- [Processamento de eventos](https://app.ebinex.com/assets/orderProcessingService-bMo3zcUp.js).
- Sessões observadas: DevTools do Brave para inventário inicial; Paseo para
  inspeção de fonte/consultas e primeiro diagnóstico; Chrome/agent-browser para
  gráfico funcional, troca de ativo/período, três ordens demo, histórico, reconexão,
  filtragem de decimais e cinco ciclos de bloqueio/liberação M1.
