# Cobertura do catálogo e da API pública

Esta matriz descreve evidência para uma implementação futura. O SDK continua um
scaffold: login, consultas, streams e ordens levantam `FeatureNotImplementedError`.
Uma observação no navegador TEST não valida uma integração Python nem o ambiente
REAL. A fonte estruturada é [catalog.json](catalog.json), em `sdk_coverage`;
o [verificador offline](README.md#validação-offline) compara essa cobertura com a
API encontrada por AST em `client.py` e nos quatro serviços.

`Parcial` significa evidência limitada ao cenário indicado; `fonte` significa
referência estática no cliente público. Nenhum contrato desta entrega está pronto
para integração. Cada ID abaixo pode ser localizado no catálogo por seu campo `id`.

## Ciclo de vida

| Operação atual | IDs ou lacuna explícita | Evidência TEST e comportamento atual | REAL / modalidade |
| --- | --- | --- | --- |
| `client.__init__` | `connection-lifecycle` | Construção local: configuração padrão TEST, quatro serviços e nenhuma sessão/transporte aberto. | Mesmo contrato local; não valida conexão em REAL. Modalidade não se aplica. |
| `client.is_connected` | `connection-lifecycle` | Hoje verifica apenas `_session is not None`, inicialmente falso. Socket, STOMP, canal de ordens e gráfico são estados distintos na investigação. | Prontidão REAL desconhecida; modalidade não se aplica. |
| `client.connect` | `http-auth-login`, `sockjs-negotiation`, `connection-lifecycle`, `stomp-order-ready-send`, `stomp-order-ready-message` | Login pela UI e reconexão TEST observados. Sem credenciais levanta `AuthenticationError`; com credenciais chama o login ainda pendente. Autenticação nativa e negociação completas são lacunas. | Nenhuma conexão Python validada em TEST ou REAL. Prontidão deve preceder cada operação, qualquer que seja o modo. |
| `client.disconnect` | `connection-lifecycle` | Hoje apenas limpa `_session`; nenhum transporte é aberto pelo scaffold. Fechamento do socket de navegador foi observado após liquidação. Limpeza de tarefas/transporte Python pendente. | Sem evidência de encerramento REAL; modalidade não se aplica. |
| `client.__aenter__` | `connection-lifecycle`, `http-auth-login` | Chama `connect`; em falha chama `disconnect` e propaga a exceção. Sessão operacional não implementada. | Mesmo contrato local em ambos os ambientes; modalidade não se aplica. |
| `client.__aexit__` | `connection-lifecycle` | Chama `disconnect`. Cancelamento, descarte de inscrições e liberação de recursos do futuro transporte continuam pendentes. | Sem sessão operacional validada; modalidade não se aplica. |

## Serviços atuais

| Operação | IDs ou lacuna explícita | TEST | REAL / limite de modo |
| --- | --- | --- | --- |
| `auth.login` | `http-auth-login` | Login/rejeição pela UI; wire de autenticação não foi retido. Expiração, erros, desafios e Python pendentes. | Sem contrato validado em REAL; independente de modalidade. |
| `auth.logout` | `gap-auth-logout`, `connection-lifecycle` | Limpeza no cliente; revogação remota não comprovada. Não inventar `/auth/logout`. | Lacuna em ambos; independente de modalidade. |
| `accounts.list` | `http-accounts-list` | Consulta 200 no contexto TEST; resposta contém tipos de ambiente, sem IDs/valores privados. | Presença do enum REAL não valida consultas no seu contexto. Sem modalidade. |
| `accounts.select` | `context-account-selection`, `connection-lifecycle` | Troca explícita REAL → TEST, geração local 0 → 1 e restauração de inscrições observadas. Nome `x-account-session-generation` nas SUBSCRIBE de conta/notificações/execute; valor no wire não retido. Seleção usa contexto/header `accountId`, sem endpoint dedicado comprovado. | Validação de geração pelo servidor, isolamento e respostas atrasadas não exercitados; sem modalidade. |
| `accounts.balance` | `http-accounts-list`, `http-balance`, `stomp-account-subscribe`, `stomp-account-message` | Estruturas de `defaultCoinBalance` e `user_balance` observadas; necessidade da rota auxiliar de saldo ainda é fonte. | Valores privados removidos; saldo REAL e reconciliação não validados. Sem modalidade. |
| `accounts.profile` | `http-profile` | Rota vista no cliente/DevTools; dados pessoais excluídos das evidências. | Shape completo e consulta REAL pendentes; sem modalidade. |
| `market.list_assets` | `http-assets` | Lista de 37 entradas e regra OPEN + modo ACTIVE; nove elegíveis OPTION no instante da coleta. | Não atesta elegibilidade REAL. Ver matriz de modos abaixo. |
| `market.get_asset` | `http-assets` | Derivação futura da lista, preservando o símbolo do protocolo; não há lookup individual comprovado. | Mesmos limites da listagem. Este método atual não recebe `mode`. |
| `market.get_timeframes` | `http-assets` | `configModes[mode].candleTimeFrames`; M1/M5/M15 nas configurações examinadas. | Lista configurada não comprova execução por modo, timeframe ou ambiente. |
| `market.get_candles` | `http-candles` | BTCUSDX/M5, parâmetros temporais em milissegundos; bordas, limites e paginação incompletos. | Sem consulta REAL validada. Resolução do gráfico não equivale à modalidade de ordem. |
| `market.stream_candles` | `stomp-graph-subscribe`, `stomp-graph-unsubscribe`, `stomp-graph-message`, `stomp-account-subscribe`, `stomp-account-message` | `trade` no gráfico; `candles_history` no canal `/user/topic/TEST`. Contextos IDXUSDT/M1 e BTCUSDX/M1/M5; troca e descarte de inscrições observados. | Continuidade, perdas e dados REAL não validados. Sem inferir suporte de ordens. |
| `market.stream_ticker` | `stomp-account-subscribe`, `stomp-account-message` | `ticker` observado em `/user/topic/TEST`; ritmo, semântica completa e tratamento de falhas parciais. | Sem stream REAL validado; independente de modo de execução. |
| `market.stream_order_book` | `stomp-book-subscribe`, `stomp-book-unsubscribe`, `stomp-book-message` | `book_orders`/`book_order` no canal de livro; o destino do evento genérico `book` não foi retido. Snapshot/delta e correlação completos pendentes. Evento do livro não confirma ordem própria. | Sem stream REAL validado; o destino de livro parametriza ambiente/símbolo/timeframe. |
| `orders.place` | `stomp-execute-send`, `stomp-execute-message`, `stomp-order-ready-send`, `stomp-order-ready-message`, `ui-investment`, `ui-entry-window`, `order-scheduling` | Três ordens de navegador TEST/OPTION/M1, BTCUSDX/IDXUSDT, BULL/BEAR. Prova suportada sem navegador, validações do servidor e resultado ambíguo bloqueiam integração. | Zero ordens REAL. Retrações sem execução observada. `Direction.CALL/PUT` ainda precisa de mapeamento explícito. |
| `orders.get` | `gap-order-lookup`, `http-orders-history` | Histórico pode ajudar a reconciliar; não comprova lookup completo por ID. Não inventar `GET /orders/{id}`. | Lacuna nos dois ambientes e em todas as modalidades. |
| `orders.wait_result` | `stomp-account-subscribe`, `stomp-account-message`, `stomp-execute-message`, `order-scheduling` | PENDING → OPEN → WIN/LOSE em três ordens; demais terminais, doji e perda de conexão durante envio pendentes. | REAL e retrações sem evidência operacional; M5/M15 não exercitados em ordens. |
| `orders.history` | `http-orders-history`, `http-history-filters` | Array, filtros e registros legados sem `clientOrderId`; paginação completa pendente. Filtros auxiliares são fonte. | Histórico REAL não validado; não generalizar estrutura de execução por modo. |

## Ambientes e modalidades

Esta tabela se aplica à elegibilidade e às operações de ordens da matriz acima.
Conta, perfil, autenticação e ciclo de vida não têm modalidade própria. Candles e
gráfico têm resolução; sua coleta não comprova execução na modalidade homônima.

| Ambiente | Modo | Ativos/tempos | Envio, resultado e histórico | Prontidão nativa |
| --- | --- | --- | --- | --- |
| TEST | `OPTION` | `http-assets`: OPEN + configuração presente + ACTIVE. BTCUSDX ativo; BTCUSDT OPEN sem modalidade ativa. M1/M5/M15 configurados. | Três ordens M1; BULL/BEAR e WIN/LOSE; duas linhas IDXUSDT localizadas no histórico por horário/símbolo/direção. | Bloqueada por prova suportada, autenticação/transporte e reconciliação ambígua. |
| TEST | `RETRACTION_DURATION` | Configuração examinada inativa; ausência de configuração nunca implica elegibilidade. | Nenhuma execução; payload, janela, erro, doji e liquidação desconhecidos. | Bloqueada. |
| TEST | `RETRACTION_ENDTIME` | Configuração examinada inativa; ausência de configuração nunca implica elegibilidade. | Nenhuma execução; payload, janela, erro, doji e liquidação desconhecidos. | Bloqueada. |
| REAL | `OPTION` | Nenhuma equivalência operacional com a fotografia TEST demonstrada. | Nenhuma ordem enviada ou resultado validado em REAL. | Bloqueada. |
| REAL | `RETRACTION_DURATION` | Elegibilidade REAL não demonstrada. | Nenhuma execução observada. | Bloqueada. |
| REAL | `RETRACTION_ENDTIME` | Elegibilidade REAL não demonstrada. | Nenhuma execução observada. | Bloqueada. |

Na fotografia, BTCUSDX tinha `dojiResult=REFUND` em OPTION e `LOSS` nas retrações
inativas. Nenhum doji foi provocado/observado. `invest` inteiro saiu como string
e voltou como número; a UI recusou texto decimal. Isso mantém a escolha de
`Decimal` no SDK e deixa a validação fracionária pelo servidor em aberto.

## Escopo adjacente

Favoritos, parâmetros, relógio, filtros e composição de candles auxiliam a
investigação, sem criar métodos públicos adicionais. `POST /orders` e
`POST /orders/{orderId}/cancel` são referências REST alternativas; o caminho
ativo observado foi SEND STOMP, e não existe `orders.cancel` na API atual.
Rotas de navegação como `/login`, `/profile` e `/orders_center_trade` pertencem
à UI. OAuth, cadastro/recuperação de senha, notificações, gamificação,
championship, copy trading, cupons, depósitos, saques e exchange spot ficam
classificados no catálogo fora da cobertura operacional desta entrega.

Veja [proveniência e validação](README.md) e o
[procedimento de coleta](capture-workflow.md). A conclusão do catálogo não
implementa estes métodos nem arquiva automaticamente a mudança OpenSpec.
