# Tasks

As tarefas implementam as cinco specs deste change. Consultar decisões em
`design.md`. Todas começam pendentes: observações no navegador não comprovam
implementação Python. Se um marco de viabilidade falhar, registrar evidência e
impedimento, continuar somente trabalho independente e deixar envio/homologação
de ordens pendentes. Não encerrar a mudança como completa nesse estado.

## 1. Evidências e cobertura do recorte

- [x] 1.1 Incorporar ao catálogo as projeções sanitizadas recentes de inventário, candles, filtros de histórico, heartbeat/reconexão e operações do usuário; verificar fontes, horários, hash e limites por amostra com o verificador offline, sem inventar frames ausentes.
- [x] 1.2 Discriminar perguntas/cobertura por TEST/OPTION/M1 e separar bloqueios de REAL, retrações e outros timeframes; verificar matriz por método mantendo lacunas e dimensões existentes, com testes do catálogo para a classificação.
- [x] 1.3 Atualizar docs/protocol/README.md, coverage.md e capture-workflow.md com a base nova e os marcos nativos; verificar links e executar `uv run python tools/validate_protocol_catalog.py` e `uv run python tools/validate_protocol_catalog.py --check-schema`.

## 2. Contratos públicos e contexto compartilhado

- [x] 2.1 Acrescentar modelos imutáveis de timing/prontidão/correlação e erros de prazo, conflito, armazenamento e intervenção; verificar testes de fuso, alinhamento M1, Decimal, repr seguro e compatibilidade de construção dos modelos atuais.
- [x] 2.2 Introduzir contexto interno compartilhado e injeção de transportes/clock/stores sem I/O nos construtores; verificar que todos os serviços usam o mesmo contexto e que exemplos de inspeção permanecem offline.
- [x] 2.3 Definir opções separadas de persistência de autenticação e journal obrigatório para ordens, TTLs, budgets, fila e retry; verificar validação de configuração inválida/ausente e readiness sem journal, com testes offline.
- [x] 2.4 Documentar os contratos aditivos, a mudança semântica de is_connected, connect utilizável para consultas e os métodos ainda pendentes em README.md e docs/architecture.md; verificar exemplos e imports públicos, sem dependência de navegador.

## 3. HTTP, autenticação nativa e conta TEST

- [x] 3.1 Implementar transporte HTTP compartilhado com timeouts, cleanup, tradução de erros e redaction; verificar por transporte falso casos de autenticação, rate limit, resposta inválida e falha de rede sem segredos na saída.
- [x] 3.2 Implementar login nativo e validação de sessão pelos contratos verificados, classificando 2FA/CAPTCHA e rejeição de credenciais; verificar testes offline e uma consulta nativa opt-in sem registrar credenciais ou tokens. Esse é o marco de autenticação.
- [x] 3.3 Implementar consulta/seleção de contas TEST e saldo com identidade/ambiente/generation explícitos; verificar fixtures sintéticas, isolamento de resposta antiga e rejeição de troca durante tentativa em andamento.
- [x] 3.4 Criar testes reais de consulta com marcador integration e ativação explícita, desabilitados por padrão, e documentar autenticação/intervenção; verificar pytest padrão sem rede e relatório nativo separado para login, conta e saldo.

## 4. Enquadramento SockJS/STOMP

- [x] 4.1 Implementar codec SockJS para open, mensagens, heartbeat, close e envelopes inválidos, com fixtures de parser identificadas; verificar testes de sequências parciais/múltiplas e não reutilizar projeções documentais como frames brutos.
- [x] 4.2 Implementar codec STOMP 1.2 incremental com content-length em bytes, UTF-8, escaping aplicável e exceções CONNECT/CONNECTED; verificar testes de fragmentação, múltiplos frames, bodies e falhas de protocolo.
- [x] 4.3 Documentar fronteiras de I/O/enquadramento e proveniência das fixtures; verificar que codecs funcionam offline e não importam serviços, browser ou dados de conta.

## 5. Armazenamento protegido e propriedade exclusiva

- [x] 5.1 Selecionar dependência consolidada de criptografia autenticada e formato versionado, atualizando pyproject.toml e uv.lock; verificar `uv sync` e teste de adulteração que falha fechado, documentando algoritmo e gestão externa da chave.
- [x] 5.2 Implementar store com escrita atômica durável, vínculo de identidade/conta/ambiente, permissões privadas e lock entre processos em Windows/Linux; verificar testes de crash no write, ACL/permissões inseguras, versão desconhecida e proprietário concorrente.
- [x] 5.3 Implementar restauração, invalidação local e namespaces separados de sessão/journal, sem persistir senha; verificar chave incorreta, expiração, token inválido e preservação de tentativas ao desconectar/invalidate. Logout remoto só ganha suporte se verificado, com limitação explícita nos demais casos.
- [x] 5.4 Documentar backup/recuperação de chave, bloqueio por journal irrecuperável e expurgo explícito; verificar exemplos com valores fictícios e `git check-ignore` para novos caminhos de sessão, journal, chaves e logs, preservando .env.example e uv.lock.

## 6. Supervisor, dispatcher e prontidão

- [x] 6.1 Implementar transporte WebSocket e negociação /ws/info/SockJS/STOMP pelo contrato ativo, sem URLs privadas nos logs; verificar handshake/erro/close em testes offline e conexão de consulta opt-in.
- [x] 6.2 Implementar leitor único, dispatcher, correlações/receipts, inscrições e handshake order-ready/resume-ready verificados; testar timeout/cleanup, confirmação ausente, eventos de generation antiga e envelopes diferentes por destino.
- [x] 6.3 Implementar heartbeat negociado, detecção de silêncio e reconexão supervisionada com primeira tentativa rápida/backoff/jitter; verificar relógio falso, perda silenciosa, recuperação, intervenção de autenticação e limites sem busy loop.
- [x] 6.4 Implementar estimativa de relógio do broker com idade/incerteza e deadlines monotônicos; testar desvio, atraso de amostra, expiração, salto de relógio de parede e ausência de fonte confiável bloqueando ordens.
- [x] 6.5 Integrar snapshot de prontidão separado de is_connected e sincronização de consulta em connect, incluindo motivo de ordens indisponíveis; verificar startup parcial, falta de prova/journal, restauração de inscrições e lacuna/overflow retirando prontidão.
- [x] 6.6 Documentar estados, buffers e lifecycle e verificar por testes de cancelamento/desconexão durante connect/backoff/receive que não ficam tarefas, sockets ou retries após encerramento.

## 7. Ativos e mercado M1

- [x] 7.1 Implementar inventário completo, seleção elegível por modo, get_asset e timeframes com cache/freshness em segundo plano; testar ativo OPEN com OPTION inativo, símbolos parecidos, configuração desconhecida e mudança de elegibilidade sem allowlist fixa.
- [x] 7.2 Implementar candles e stream M1 pelos contratos verificados, com Decimal, timestamps com fuso e tratamento explícito de lacunas; verificar testes de ordenação, range/limit e envelope, mais consulta nativa em ativos distintos.
- [x] 7.3 Documentar parâmetros observados, TTLs e limitações em exemplos/mercado e matriz por método; verificar que o caminho de sinal com caches válidos não refaz login nem inventário completo por chamada.

## 8. Autorização e reconciliação antes de liberar envio

- [x] 8.1 Investigar interactionProof e autorização no caminho ativo; entregar evidência sanitizada e conclusão de viabilidade. A ordem nativa TEST aceita e reconciliada sem prova fundamenta a revisão autorizada do gate para sessão/conta TEST, sem alegar suporte oficial ou REAL.
- [x] 8.2 Implementar autorização nativa TEST com opt-in enable_test_orders, sessão válida, contexto e expiração verificados, sem extração do navegador ou provider fictício; verificar testes offline e envio pela API pública opt-in, documentando a evidência de aceitação e seus limites.
- [x] 8.3 Implementar histórico TEST com filtros explícitos, paginação limitada, deduplicação e projeção segura, e lookup por IDs sobre contratos verificados; testar páginas repetidas, conta divergente, resultado ausente e registro legado sem clientOrderID, com consulta nativa opt-in.
- [x] 8.4 Implementar correlação e classificação confirmada/inconclusiva, reservando rejeição à evidência autoritativa verificada e preservando UNKNOWN quando ausência não prova não envio; verificar eventos perdidos, histórico parcial e retomada. Documentar esse marco antes da publicação.

## 9. Sinais, journal e envio OPTION/M1

- [x] 9.1 Implementar timing opcional de place, próxima vela fixa, cutoff mínimo de 5 s e orçamento configurado, validando investimento inteiro e direção CALL/PUT para BULL/BEAR pelo envelope verificado; testar limites temporais e rejeições sem publicar.
- [x] 9.2 Implementar journal durável por signal_id/conta, hash de intenção e clientOrderID estável com exclusão por chave; testar repetição idêntica, conflito, concorrência e falha de persistência impedindo envio.
- [x] 9.3 Implementar espera limitada por prontidão, capacidade de fila e preflight final de conta, ativo, saldo, autoriza??o e prazo; verificar testes de recuperação antes/depois do deadline, cancelamento anterior a dispatch e sinais não enviados após restart.
- [x] 9.4 Implementar publicação somente após os marcos 3.2, 8.2 e 8.4, com DISPATCHING durável anterior a bytes e aceitação autoritativa; testar fronteiras de crash, timeout/cancelamento antes/depois do marco e resultado UNKNOWN sem segundo envio.
- [x] 9.5 Implementar PENDING/OPEN/terminal, get e wait_result correlacionados a IDs e tempos do broker; testar operações em ativos diferentes na mesma vela, duplicação/ordem de eventos e recuperação por histórico sem regressão terminal.
- [x] 9.6 Conferir início/duração aceitos contra o alvo: testar vela divergente ou horário ausente preservando a ordem real, emitindo erro tipado e suspendendo prontidão até ressincronização, sem NOT_SENT, cancelamento automático ou retry; documentar que deadline local não garante recepção tempestiva no servidor.
- [x] 9.7 Integrar retomada do journal à recuperação/restart, liberando novos sinais independentes após classificação das lacunas e bloqueando a identidade ambígua; verificar testes de journal DISPATCHING/UNKNOWN, falta de chave e ausência de replay dos sinais não enviados.
- [x] 9.8 Documentar timing, semântica de retorno PENDING, cancelamento, deduplicação por identidade e ausência de garantia exactly-once; verificar exemplos de API com fakes explícitos e métodos fora do recorte ainda levantando erro de não implementação.

## 10. Verificação integrada e observabilidade

- [x] 10.1 Integrar métricas/diagnósticos de startup, prontidão, recuperação, prazo e dispatch/ack sem dados privados; verificar testes de redaction em erros HTTP, URLs de WebSocket, repr, raw e relatórios, incluindo entradas malformadas.
- [x] 10.2 Criar cenário offline de ponta a ponta com transportes falsos para login/restore → TEST → realtime → sinal → PENDING → OPEN → terminal, mais recuperação e envio ambíguo; verificar que o cenário não usa rede e que toda simulação é identificada.
- [x] 10.3 Executar `uv sync`, `uv run python examples/inspect_scaffold.py`, `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` e `uv run python -m build`, além do verificador/schema do catálogo; registrar resultados e confirmar pytest padrão sem integrações ou ordens.

## 11. Homologação nativa explícita em demonstração

- [x] 11.1 Entregar roteiro/harness manual separado da suíte padrão, com opt-in, limites obrigatórios de quantidade/valor, confirmação TEST por execução e relatório sanitizado; verificar que sem opt-in ou com contexto REAL/incerto nenhuma ordem pode ser enviada.
- [x] 11.2 Homologar consultas nativas, conexão por pelo menos 60 minutos, reconexão limpa sem ordens abertas e restauração protegida após restart; registrar ambiente, fontes, tempos, lacunas e se renovação natural foi observada, sem promover teste simulado a evidência real.
- [x] 11.3 Após todos os marcos, executar roteiro demo limitado em ativos elegíveis distintos, incluindo duas identidades na mesma vela quando permitido, acompanhando aceitação e liquidação; verificar IDs/conta/alvo/resultados efetivos e confrontar com histórico, sem forçar resultados ou enviar REAL.
- [x] 11.4 Validar em ambiente Linux equivalente permissões/chave, propriedade única, sessão/journal e retomada, sem implantar VPS; registrar resultado e manter a alegação de modo VPS pendente se esse ambiente ainda não estiver disponível.
- [x] 11.5 Consolidar relatório de homologação e cobertura por método/etapa com métricas e amostras, marcos cumpridos e limitações; verificar coerência com evidências e specs, executar `openspec validate implement-option-m1-continuous-session --strict` e solicitar revisão independente antes de declarar a implementação completa.
