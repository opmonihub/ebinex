# Proposal

## Why

O usuário pretende manter um cliente na futura VPS Linux aguardando sinais para
entrar na vela indicada, sem repetir login a cada entrada. O SDK ainda é um
scaffold: a investigação no navegador oferece uma base para implementar e homologar
TEST/OPTION/M1, mas não comprova autenticação, persistência ou ordens pelo Python.

## What Changes

- Implementar autenticação nativa e restauração opcional de sessão protegida,
  validando identidade e conta TEST antes de liberar operações.
- Manter HTTP e SockJS/STOMP compartilhados, heartbeat negociado, reconexão em
  segundo plano, restauração de inscrições e prontidão observável do canal de ordens.
- **BREAKING**: `is_connected` passa de presença local de sessão para conexão
  STOMP estabelecida; a nova prontidão de ordens é exposta separadamente.
- Implementar consultas necessárias de conta, saldo, ativos elegíveis, candles M1
  e eventos; usar configuração atual dos ativos em vez de uma lista fixa.
- Acrescentar contexto temporal e identidade de sinal ao envio OPTION/M1. Esperar
  uma recuperação breve enquanto houver prazo para a vela original; expirar sem
  envio quando o prazo terminar, sem transferir a entrada para outra vela.
- Correlacionar aceitação PENDING, abertura e liquidação, inclusive operações
  simultâneas em ativos diferentes. Persistir tentativas e reconciliar envios
  ambíguos sem republicação automática.
- Tratar aquisição suportada de `interactionProof`, autenticação nativa e
  reconciliação como marcos obrigatórios: contratos injetáveis ou êxito no
  navegador não significam homologação nativa concluída.
- Atualizar o catálogo com as evidências recentes e criar testes offline,
  exemplos e um roteiro explícito de homologação em demo, incluindo retomada
  após reinício e medições de prontidão/latência para a futura VPS.

O primeiro escopo operacional é TEST/OPTION/M1. REAL, execução M5/M15, retrações,
depósitos, saques, estratégias, recepção externa de sinais e implantação da VPS
ficam fora desta mudança. Valores inteiros e fechamento preventivo da janela de
entrada são políticas conservadoras do SDK, não validações do servidor comprovadas.

## Capabilities

### New Capabilities

- `demo-session`: autenticação nativa, seleção TEST, sessão protegida e seu ciclo
  de vida, independente de navegador.
- `continuous-realtime`: enquadramento SockJS/STOMP, inscrições, relógio,
  prontidão e recuperação contínua da conexão.
- `option-m1-execution`: elegibilidade, prazo de sinal, envio, identidade,
  acompanhamento e reconciliação de ordens TEST/OPTION/M1.
- `demo-homologation`: evidências e critérios verificáveis para declarar cada
  parte do fluxo Python homologada em demonstração.

### Modified Capabilities

- `protocol-catalog`: esclarecer que catalogação isolada preserva o scaffold,
  enquanto alegações operacionais posteriores exigem implementação e homologação
  nativas próprias. As demais regras de proveniência e prontidão são preservadas.

A base existente é a spec principal `protocol-catalog` e o catálogo entregue em
`archive/2026-11-14-catalog-ebinex-protocol`.

## Impact

- Implementação futura em `src/ebinex_sdk/`: fachada, configuração, modelos,
  serviços, transportes HTTP/WebSocket, codecs e novos componentes internos de
  sessão, prontidão e registro de tentativas, preservando as responsabilidades
  descritas em `docs/architecture.md`.
- Assinaturas assíncronas ampliadas de forma aditiva, com `Decimal`, datas com fuso,
  modelos imutáveis e erros tipados. Métodos fora do recorte continuam explícitos
  como não implementados; não haverá respostas simuladas.
- Persistência opt-in com criptografia autenticada de biblioteca consolidada,
  chave fornecida pelo consumidor e fora do diretório dos dados, sem senha em
  disco, carregamento automático de `.env` ou dependência de navegador no runtime.
  Dependência e lock serão atualizados na implementação.
- Documentação, catálogo e fixtures sanitizadas, exemplos, testes unitários e
  integração opt-in. A suíte padrão permanece offline e não envia ordens.
- A homologação de ordens permanece incompleta se qualquer marco de viabilidade
  estiver sem solução suportada; não se substitui esse resultado por ordens feitas
  pela interface nem se amplia o escopo para REAL.

## Atualiza??o ap?s execu??o nativa

Em 2026-11-14 uma ordem TEST/OPTION/M1 foi aceita sem interactionProof e conferida
por identidade, hist?rico e agenda. O usu?rio pediu concluir o SDK e ajustar
os pontos necess?rios. O marco passa a exigir opt-in e autoriza??o por sess?o/conta
TEST nesse contrato observado, sem afirmar suporte oficial ou REAL. O diagn?stico
n?o substitui a homologa??o pela API p?blica orders.place.
