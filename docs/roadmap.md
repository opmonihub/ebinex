# Cobertura planejada

O [catálogo do protocolo](protocol/README.md), seu schema e verificador offline,
as [evidências documentais](../tests/fixtures/protocol/README.md) e a
[matriz por operação/ambiente/modalidade](protocol/coverage.md) entregam a base
investigada para o trabalho abaixo. Validade estrutural do catálogo não significa
integração implementada: todos estes itens continuam pendentes no runtime.

- [ ] Autenticação HTTP: login, sessão, expiração e fluxos de 2FA/captcha quando exigidos.
- [ ] Conta e perfil: contas disponíveis, seleção de ambiente e saldo.
- [ ] Mercado: ativos, detalhes, horários, status, payout e tempos por modalidade.
- [ ] Histórico de candles e relógio da corretora.
- [ ] SockJS/STOMP: conexão, heartbeat, subscriptions, cancelamento e reconexão.
- [ ] Streams de candles, preços e livro de ordens, conforme suporte verificado.
- [ ] Ordens: validar payloads de cada modalidade suportada pela Ebinex.
- [ ] Confirmação de envio, ID da corretora, estado, resultado e histórico.
- [ ] Reconciliação de envios ambíguos, sem repetir uma ordem automaticamente.
- [ ] Tratamento de erros e limitação de requisições observados no protocolo real.
- [ ] Capturas sanitizadas adequadas a parsers e testes de integração explicitamente habilitados.
- [ ] Exemplos operacionais e documentação da API pública estabilizada.

"Completa" será medido pela cobertura dos recursos verificados da integração,
com uma matriz por modalidade. Cadastro, alteração de credenciais, depósitos e
saques precisam de um escopo próprio; não são incluídos automaticamente.

Antes de ordens nativas, resolver o mecanismo suportado para `interactionProof`,
autenticação/desafios, negociação e prontidão de canal, e reconciliação de envio
ambíguo. As três ordens de navegador TEST/OPTION/M1 não cobrem REAL, retrações,
demais timeframes, doji ou falha durante publicação. O bloqueio de 5 s e a recusa
de texto decimal foram observados na UI; sua validação pelo servidor segue aberta.

A entrega do catálogo não executa novas mutações, implementa os serviços nem
arquiva a mudança OpenSpec. Implementação e validação operacional exigem mudanças
próprias, apoiadas nos contratos cuja prontidão tenha sido demonstrada.
