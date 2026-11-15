# Diagnóstico de problemas

[Índice](README.md) · [Execução](order-execution.md) · [Cobertura](protocol/coverage.md)

## Conexão e prontidão

`is_connected=True` confirma STOMP estabelecido. Para entender um bloqueio,
consulte `client.readiness`: estado, geração e requisitos são um snapshot
imutável, sem identidade privada. READY de consultas e autorização de ordens
são requisitos distintos.

| Motivo de prontidão | O que conferir |
| --- | --- |
| `authentication_required` | Autenticação ou restauração validada no servidor |
| `test_account_required` | Conta TEST regular confirmada |
| `stomp_disconnected` | Conexão e negociação STOMP |
| `heartbeat_unavailable` | Lease do heartbeat negociado |
| `clock_unavailable` | Amostra recente e incerteza dentro do orçamento |
| `subscriptions_unconfirmed` | Receipts das inscrições da geração atual |
| `handshake_unconfirmed` | Probes resume-ready e order-ready |
| `reconciliation_required` | Classificação das tentativas após recuperação ou lacuna |
| `journal_unavailable` | Chave externa, permissões, integridade e posse exclusiva |
| `proof_unavailable` | Motivo legado: autorização TEST indisponível; confira opt-in e sessão |
| `session_not_ready` | Estado diferente de READY; considere os demais motivos |

O contrato nativo TEST usa `authorization_ready` sem fabricar
`proof_available`. Um journal não configurado e `enable_test_orders=False`
mantêm ordens indisponíveis mesmo em uma sessão de leitura saudável.
Consulte [configuração](configuration.md) e [arquitetura](architecture.md).

## Erros e ação técnica

| Erro ou condição | Interpretação e ação |
| --- | --- |
| `InterventionRequiredError` | Desafio de autenticação; aguarde intervenção pelo fluxo normal |
| `AuthenticationError` | Verifique a sessão/conta; restauração precisa de validação no servidor |
| `UnsupportedMarketError` | Consulte configuração atual e escopo suportado; descoberta não habilita execução |
| `CandleGapError` | Use `candles` e `gaps` para decidir sobre a série; não preencha dados silenciosamente |
| `OrderDeadlineError` | A janela fixa expirou; confira o estado persistido antes de concluir NOT_SENT |
| `OrderConflictError` | Mesma identidade com intenção diferente; preserve a tentativa original |
| `OrderSubmissionUnknownError` | Dispatch pode ter ocorrido; reconcilie pelos mesmos IDs, sem nova publicação |
| `ReconciliationInconclusiveError` | Busca limitada não confirmou a identidade; `.result` preserva o diagnóstico |
| `OrderScheduleMismatchError` / `OrderScheduleUnverifiedError` | A ordem existe em `.order`; acompanhe-a e confira agenda, sem substituí-la |
| `StorageBusyError` | Outro processo possui o store; encerre o proprietário normalmente, sem apagar o lock |
| `StorageError` | Interrompa novos envios; preserve journal e investigue `reason`, código e domínio seguros |
| `FeatureNotImplementedError` | Método fora do recorte implementado; confira a matriz de cobertura |

Depois de falha de journal, esse cliente permanece bloqueado para execução.
Feche-o, recupere o armazenamento e reconcilie antes de avaliar novos sinais.
Não apague dados ou gere outra chave para liberar uma identidade inconclusiva.
O procedimento está em [backup e recuperação](protected-storage.md#backup-e-recuperação).

## Investigar UNKNOWN

1. Preserve a identidade e a intenção da tentativa no journal. Timeout,
   cancelamento após dispatch, RECEIPT ou erro sem ID não provam rejeição.
2. Consulte `orders.reconcile` com IDs exatos e filtros explícitos. Uma resposta
   vazia, mesmo após busca completa naquele recorte, continua inconclusiva.
3. Se houver ordem confirmada, acompanhe sua liquidação e confira conta,
   intenção e agenda autoritativas. Resultado financeiro não é falha técnica.
4. Preserve resultados inconclusivos e evidências originais. Reobservar não
   transforma retroativamente uma execução com erros em execução limpa.

Chamadas que o SDK comprovou como NOT_SENT permanecem distintas de UNKNOWN.
A [carga M1](m1-load-test.md) usa esse fato para decidir continuidade; uma
exceção genérica de ordem não basta para estabelecer ausência de publicação.

## Logs e relatórios

Registre etapa, horário UTC, duração monotônica, categoria fixa e requisitos de
prontidão. `orders.diagnostics` fornece contagens e últimas amostras; percentis
exigem medições por tentativa. Para storage, permita somente categorias fixas e
códigos numéricos de `native_code`/`native_code_domain`.

Não serialize indiscriminadamente modelos, exceções, payloads ou variáveis locais.
IDs e segredos podem aparecer em serialização explícita mesmo quando ocultos no
`repr`. Em erros Pydantic, use `errors(include_input=False)` para diagnóstico
estruturado; `errors()` e `json()` padrão podem conservar entradas recebidas.

O executor de carga mantém JSONL incremental e checkpoints atômicos. Logs locais
são ignorados pelo Git. Registros históricos removidos da documentação de uso
podem ser recuperados no histórico Git.

## Problemas conhecidos

| Problema | Situação |
| --- | --- |
| Sobreposição entre publicação e aceite | Corrigida com fila até aceite autoritativo; liquidações continuam concorrentes |
| Falha de journal permitia novos envios por algumas rotas | Bloqueios corrigidos e testados; esse cliente permanece bloqueado até encerramento |
| Respostas desconhecidas/tardias ausentes dos logs | Observador sanitizado e encerramento corrigidos |
| Falha nativa de I/O no Windows | Causa original indeterminada; novos diagnósticos preservam categoria e código nativo |
| 19 tentativas antigas UNKNOWN | Preservadas sem replay; ausência no histórico não prova rejeição |

A carga autorizada totalizou 50 tentativas, com 31 confirmações terminais e
19 UNKNOWN anteriores à correção da fila. Depois dela, 25/25 foram confirmadas,
uma em reobservação após erro de journal; as últimas quinze não tiveram falhas
técnicas. Isso não certifica uma carga limpa de cinquenta. A
[cobertura](protocol/coverage.md) preserva os demais limites de validação.
