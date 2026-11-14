# Cobertura do catálogo e da API pública

TEST/OPTION/M1 possui consultas e runtime de ordens implementados. A sessao de
consultas registrou 3600,030 s e 719 amostras READY. O stream publico M1 foi
validado em BTC/ETH (dez e cinco candles em oito segundos por ativo), com limpeza.
Uma execução pública limitada confirmou duas ordens, BTCUSDX e ETHUSDX, na mesma
vela: ambas foram aceitas, liquidadas LOSE e confrontadas com histórico e IDs.
Restart protegido entre dois processos distintos passou sem credenciais no filho.

A fonte estruturada é [catalog.json](catalog.json), em `sdk_coverage`.
O verificador compara seus métodos com a API por AST. As seis dimensões
ambiente/modalidade são preservadas; `scoped_gaps` separa TEST/OPTION/M1 de
M5, M15, retrações e REAL. A validação estrutural não libera publicação.

## Ciclo de vida e autenticação

| Método | Implementação atual | Limite de validação |
| --- | --- | --- |
| `client.__init__` | Contexto e serviços compartilhados; nenhum I/O. | Factory opcional fornece um transporte novo a cada recuperação. |
| `client.is_connected` | Negociação STOMP ativa. | Não significa autorização para ordens. |
| `client.readiness` | Snapshot imutavel de requisitos e motivos. | Exige opt-in TEST/autorizacao/journal; proof_available permanece falso. |
| `client.connect`, `client.__aenter__` | Restore/login → TEST → inventário → inscrições, resume e relógio. | Sessão de consulta observada por 3600,030 s; renovação natural não observada. |
| `client.disconnect`, `client.__aexit__` | Cancela refresh/supervisor/consumidores; fecha sockets, HTTP e stores. | Cliente fechado exige nova instância; disco preservado. |
| `auth.login` | POST `/auth/login`, valida principal e TEST via `/users/listAccounts`. | Login nativo observado; desafio não provocado. Não contorna CAPTCHA/2FA. |
| `auth.restore` | Descriptografa e revalida `/users` e `/users/listAccounts`. | Restart nativo protegido validado; renovação natural pendente. |
| `auth.authenticate` | Restore; credenciais explícitas permitem login após revogação/expiração. | Chave incorreta/corrupção falham fechado. |
| `auth.invalidate_local` | Remove autenticação local/persistida, preserva journal. | Não revoga remotamente. |
| `auth.logout` | `FeatureNotImplementedError`. | Nenhum endpoint remoto verificado. |

## Consultas e mercado

| Método | Implementação atual | Limites |
| --- | --- | --- |
| `accounts.list`, `accounts.select` | Contas regulares, seleção TEST, geração e exclusão durante tentativa. | REAL recusado; SPOT excluído. |
| `accounts.balance` | `defaultCoinBalance` da conta selecionada, Decimal, moeda USD observada no cliente. | Valor privado excluído dos relatórios. |
| `accounts.profile` | `FeatureNotImplementedError`. | Shape público não homologado. |
| `market.list_assets` | Lista completa com `mode=None`; elegibilidade OPEN + modo ACTIVE quando filtrado. | 37 entradas, seis elegíveis na nova coleta; fotografia não é allowlist. |
| `market.get_asset`, `market.get_timeframes` | Símbolo exato, configuração por modo, TTL monotônico e refresh. | Configuração desconhecida falha fechado; execução permanece M1. |
| `market.operation_surface` | Snapshot imutável de contas por aliases e inventário, com fontes, geração e TTL. | REAL visível; descoberta não autoriza execução. |
| `market.get_candles` | GET `/dataProvider/aggregatedTrades`, M1/M5/M15, OHLCV Decimal/UTC, range/limit. | M5/M15 validados em CRXUSDT; exigem configuração ativa. `CandleGapError` contém candles/lacunas reais. |
| `market.stream_candles` | M1/M5/M15, filas próprias, receipts e lacunas explícitas; amostras nativas documentadas. | Perda encerra iterador; consumidor reinicia explicitamente. |
| `market.stream_ticker`, `market.stream_order_book` | `FeatureNotImplementedError`. | Fora do recorte. |

Caches válidos não repetem login nem inventário por consulta. Uma geração nova
invalida o contexto anterior. HTTP 401 retira autenticação/prontidão e invalida
o token persistido apenas se a resposta pertence à sessão ativa.

## Ordens e reconciliação

| Método | Implementação atual | Limites |
| --- | --- | --- |
| `orders.place` | TEST/OPTION/M1 com opt-in, alvo fixo, deadline, preflight e journal duravel antes dos bytes. | Contrato TEST observado sem interactionProof; duas ordens publicas confirmadas na mesma vela. |
| `orders.history` | GET `/orders`, símbolos explícitos, filtros, budgets/páginas limitados, deduplicação e projeção segura. | Serviço nativo consultou dez registros com `raw` vazio; amostra limitada. |
| `orders.get` | Busca exata de ID em histórico limitado; ausência levanta inconclusivo. | Nenhum endpoint inventado `/orders/{id}`; parcialidade não prova ausência. |
| `orders.wait_result` | Eventos e historico exatos, com estado terminal protegido no journal. | Timeout ou ausencia nao permitem retry. |
| `orders.reconcile` | CONFIRMED/INCONCLUSIVE por IDs exatos; recuperacao sem reenvio. | REJECTED reservado a evidencia autoritativa. |

As três ordens da coleta anterior e as duas novas operações pela UI são
evidência de navegador TEST/OPTION/M1. As novas foram BULL em BTCUSDX e ETHUSDX,
1 unidade cada, na mesma vela, e terminaram LOSE. Não comprovam publicação
Python nem homologação da etapa 11.3. Nenhuma ordem REAL foi enviada.

A investigacao de prova identificou telemetria da UI sem aquisicao nativa.
A posterior [ordem nativa](native-demo-order-result.md), sem prova, foi aceita,
confirmada por IDs e historico e terminou LOSE na vela pretendida. A autorizacao
usa sessao/conta TEST e opt-in; sem telemetria fabricada ou suporte oficial.
Veja [execucao](../order-execution.md) para UNKNOWN, cancelamento e deduplicacao.

## Escopos preservados

| Escopo | Situação |
| --- | --- |
| TEST/OPTION/M1 | Consultas, execucao e homologacao publica TEST/OPTION/M1 confirmadas; demais escopos permanecem fora. |
| TEST/OPTION/M5, M15 | Consulta/stream e ordens normais do navegador observados em CRXUSDT; parser e diagnóstico limitado offline implementados. Publicação Python permanece bloqueada até homologar autorização e agenda nativas. |
| TEST/RETRACTION_DURATION, RETRACTION_ENDTIME | Sem execução/envelope nativo homologado. |
| REAL | Sem homologação; runtime recusa seleção/envio. |

Doji, rejeicao autoritativa e renovacao natural nao foram provocados.
Recuperacao ambigua e crashes recebem testes offline, sem permitir retry.
A [validacao Linux](../linux-validation.md) distingue baseline de snapshot final;
nao corresponde a implantacao VPS. Fontes adicionais:
[stream publico](native-m1-public-api-report.json),
[uma hora de consultas](native-sdk-session-60min-report.json) e
[restart entre processos](native-sdk-process-restart-report.json).
