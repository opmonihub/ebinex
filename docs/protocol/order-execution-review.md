# Revisão independente de execução de ordens

Revisão offline em 2026-11-14, antes da homologação pública. Escopo:
`services/_execution.py`, `services/orders.py`, `services/_history.py`,
`_realtime.py`, `client.py`, `transports/websocket.py` e harness
`tools/native_order_homologation.py`. Não houve rede, credenciais, login ou ordem
real nesta revisão. Reproduções usaram os transportes sintéticos dos testes e
journal cifrado temporário, removido pelo próprio diretório temporário.

## Achados reproduzidos e corrigidos

Os três achados abaixo foram corrigidos e retestados independentemente. Os
resultados originais são preservados para tornar o diagnóstico auditável; não
descrevem a fotografia posterior às correções. Nesta revisão focal não restam
esses três bloqueios para o harness limitado TEST. A aprovação da mudança inteira
continua dependendo da validação consolidada, dos critérios OpenSpec e da
homologação nativa explicitamente autorizada pelo coordenador.

### P1 — Ordem terminal regride após descarte do cache

Local: `OrderExecution.ingest`, inicialmente linhas 150–180; `JournalEntry` em
`storage/_records.py`. O merge protege o terminal somente quando o objeto anterior
continua em `_orders`. O journal contém `state="TERMINAL"`, mas não guarda status
terminal/profit nem é usado como limite monotônico antes de aceitar o próximo
evento. O cache é explicitamente limitado e pode descartar uma ordem; restart
também começa sem esse objeto em memória.

Reprodução offline executada: criar uma ordem via `connected()` dos testes,
ingerir o mesmo ID com status WIN, limpar `_orders` para reproduzir o descarte e
ingerir a versão PENDING original. Resultado observado:

```text
terminal_before_cache_eviction TERMINAL
late_pending_after_cache_eviction PENDING ACCEPTED
```

Isso perde o fato terminal e devolve um resultado anterior como atual. A correção
precisa preservar estado terminal autoritativo no armazenamento ou recarregá-lo
sem regredir; uma proteção exclusiva do cache não cobre o caso.

### P1 — Recuperação sobrescreve confirmação recebida durante consulta

Local: `OrderExecution.recover`, inicialmente linhas 563–571. A recuperação lê um
snapshot de UNKNOWN/DISPATCHING, aguarda histórico e, se não houver resultado,
persiste novamente a entrada antiga. O worker de eventos pode confirmar ou
liquidar a ordem enquanto essa consulta está pendente. Não há lock/releitura do
estado atual antes da escrita de UNKNOWN.

Reprodução offline executada: iniciar com uma entrada UNKNOWN; substituir somente
`_history` por uma coroutine que aguarda `ingest(WIN)` e retorna `None`, simulando
histórico parcial concorrente com um evento real. Resultado:

```text
state_inside_history TERMINAL
state_after_recover UNKNOWN
cached_terminal WIN
```

A recuperação deve serializar a decisão com o worker, reler a versão atual e
preservar todo avanço autoritativo ocorrido durante I/O. Nunca usar o snapshot
anterior para sobrescrever aceitação ou resultado terminal.

### P1 — Check final precede handoff para a tarefa que envia bytes

Local: `WebsocketsTransport.send_checked`, inicialmente linhas 253–257. O check
ocorre sob o lock, mas na tarefa chamadora; `socket.send()` é iniciado em outra
tarefa criada em seguida. Entre o check e a primeira execução desse filho existe
uma oportunidade de outra callback invalidar geração, prazo ou conta.

Reprodução offline executada com `SyntheticConnector`: o check agenda
`call_soon` para invalidar um sinalizador de prontidão; o socket sintético mede
esse sinalizador na entrada de `send`. Resultado:

```text
actual_ready_in_socket_send False messages_sent 1
```

Recomendação: executar o check na própria coroutine que invoca `socket.send`,
imediatamente antes dessa invocação, mantendo o lock e o budget. Isso elimina o
handoff evitável entre a decisão final e o início de I/O; não constitui garantia
de recebimento tempestivo pelo servidor.

Os três achados foram enviados ao implementador e ao coordenador com os repros.
O implementador adicionou snapshot tipado de ordem ao journal, atualização
monotônica de recuperação sob lock e check final na tarefa que invoca o socket.
A revisão releu essas correções e repetiu as reproduções independentemente:

```text
P1_1_after_cache_eviction WIN TERMINAL
P1_2_after_concurrent_recover TERMINAL
P1_3_ready_at_socket_send True messages 1
```

Regressões adicionais cobrem restart com histórico inconclusivo, recusa de extensão
privada em `raw`, journal terminal, correlação e check no mesmo task do I/O. A
execução focal de `test_order_execution.py`, `test_order_wire.py`,
`test_websocket_transport.py` e `test_native_order_homologation.py` terminou com
**107 testes passando em 9,72 segundos**. Isso é evidência offline, sem ordens reais.

## Harness público

A leitura do harness encontrou gates explícitos de TEST, investimento 1, máximo
de duas ordens e símbolos distintos BTCUSDX/ETHUSDX na CLI. O journal preexistente
bloqueia uma nova execução. O harness usa a API pública, não contém publicação
direta de wire nem retry de ordem ambígua, segue a ordem real em divergência de
agenda e exige terminal, IDs, conta, histórico e horário para `confirmed=True`.
Os relatórios contêm classificações/tempos, sem payloads ou identificadores reais.

A proteção de caminhos é reutilizada do probe anterior, antes dos prompts e antes
de escrever: report fora dos dados protegidos, distinto da chave, sem aliases
symlink/reparse e sem hardlink conhecido. As seis verificações unitárias atuais
cobrem expansão de ambiente/valor/quantidade, opt-in ausente, preview e colisão com
a chave; a existência desses testes não substitui execução do harness nativo.

Não foi identificado um segundo mecanismo de envio ou retry no harness. Seus
seis testes offline também passaram isoladamente. A revisão focal não encontrou
outro bloqueio no harness para a execução limitada pelo coordenador; nenhum
resultado offline foi classificado como homologação nativa.

## Continuação: preflight sem envio e reconexão limpa

O relatório `native-public-order-preflight-report.json` registra duas falhas locais
de prazo, com zero dispatches. Selecionar a próxima vela somente quando o segundo
do broker está entre 2 e 24 evita a ambiguidade de relógio na virada sem alterar
o alvo depois de `place`. Reutilizar o mesmo journal é permitido pelo harness
somente se todas as tentativas anteriores forem NOT_SENT, sem broker ID; UNKNOWN,
DISPATCHING, ACCEPTED ou TERMINAL continuam bloqueando nova homologação. Isso
não é retry de uma tentativa de resultado ambíguo.

A revisão dessa continuação encontrou dois ajustes necessários antes do próximo
run: `_clean_reconnect` inicialmente usava `list_assets()` com o filtro padrão
OPTION, omitindo ativos fechados/inativos da consulta de PENDING/OPEN; deve usar
inventário completo com `mode=None`. Além disso, `complete=True` era mantido se
as ordens fossem confirmadas mas a reconexão retornasse `ok=False`; o resultado
global precisa incorporar a etapa de reconexão ou declarar explicitamente a sua
falha. Ambos foram comunicados ao coordenador.

Os dois ajustes foram corrigidos e relidos: inventário completo em `mode=None`;
`orders_complete` separado de `complete`, que exige `clean_reconnect.ok=True`.
Os oito testes offline do harness passaram novamente, independentemente, em 5,43
segundos, incluindo a asserção de `mode=None` e histórico parcial/ordem aberta
impedindo fechamento. Não restou bloqueio identificado nessa continuação para os
novos sinais dentro do limite autorizado, usando o mesmo journal e sem replay de
tentativas ambíguas. A revisão não leu o journal privado; sua condição foi conferida
pelo coordenador proprietário da sessão.
