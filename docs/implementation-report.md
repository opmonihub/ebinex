# Relatorio consolidado de implementacao

A mudanca implementa autenticacao, consultas TEST, realtime SockJS/STOMP, mercado M1, armazenamento protegido e execucao TEST/OPTION/M1 com journal duravel. O envio publico exige opt-in explicito, sessao/conta TEST, preflight, alvo fixo, cutoff de cinco segundos e checagem sob o lock de transporte. `interactionProof` nao e fabricado nem extraido do navegador.

## Homologacao publica

O harness publico executou duas ordens independentes na mesma vela, com investimento 1, em BTCUSDX e ETHUSDX. As duas foram aceitas como `PENDING`, liquidadas `LOSE` e confirmadas por broker ID, client ID, conta TEST, alvo e historico. Nao houve retry automatico. A execucao esta registrada em [native-public-order-homologation-report.json](protocol/native-public-order-homologation-report.json).

Uma execucao anterior deixou uma tentativa `UNKNOWN/INCONCLUSIVE`; ela permanece no journal protegido e no [relatorio de reconciliacao](protocol/native-public-order-reconciliation-report.json), sem republicacao. As duas tentativas posteriores usaram identidades novas e independentes, conforme o contrato de recuperacao.

A mesma execucao consultou todo o inventario de 37 ativos e os timeframes M1/M5/M15, confirmou zero ordens `PENDING`/`OPEN` no escopo completo e realizou reconexao limpa em 1421 ms com a mesma conta TEST.

## Validacao

A suite Windows passou com 793 testes e 3 skips esperados: dois por symlink nao permitido e uma integracao desativada. Ruff, formatacao, MyPy, build, catalogo/schema e OpenSpec strict passaram. O snapshot Linux separado passou com 791 testes e 5 skips, incluindo roundtrip protegido entre processos, journal terminal, permissoes privadas e chave externa.

A API publica M1 recebeu candles de BTCUSDX e ETHUSDX e liberou listeners/receipts. A observacao de consultas de 3600,030 s teve 719 amostras READY. Restart entre processos restaurou sessao protegida sem credenciais no filho. Renovacao natural nao foi observada.

## Limites

O suporte continua restrito a TEST/OPTION/M1. REAL, retracoes, M5/M15, perfil, logout remoto, ticker e livro permanecem fora do recorte. Nao ha garantia exactly-once no servidor, retry automatico, CAPTCHA/2FA bypass, VPS ou suporte oficial universal.

A mudanca OpenSpec foi arquivada apos as 47 tarefas serem concluidas com as evidencias acima. Nenhuma credencial, token, ID privado ou conteudo de ordem foi incluido nos relatorios sanitizados.
