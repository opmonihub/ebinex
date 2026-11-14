# Proposal

## Why

O SDK ainda é um scaffold e precisa de contratos verificáveis para autenticação,
contas, mercado e ordens. A inspeção da sala e dos bundles públicos em 2026-11-13
encontrou HTTP, SockJS/STOMP, caminhos alternativos de execução e configurações
divergentes de conexão; copiar apenas nomes de endpoints produziria uma integração
incompleta e potencialmente incorreta.

## What Changes

- Criar um catálogo estruturado de contratos HTTP, destinos STOMP, eventos,
  autenticação, seleção de conta, ciclo de conexão e comportamento de falhas.
- Relacionar cada método público existente do SDK às evidências necessárias,
  diferenciando tráfego observado, referência no cliente público, inferência e lacuna.
- Manter origem, data, versão/hash do cliente inspecionado, parâmetros, estruturas,
  efeitos e pendências por contrato, sem declarar que descoberta estática comprova
  suporte do servidor ou funcionamento pelo Python.
- Estabelecer coleta por ferramentas de rede e inspeção programática; capturas de
  tela serão apenas apoio para interação que não tenha interface estruturada.
- Definir fixtures sanitizadas e validação offline do catálogo, incluindo proteção
  contra credenciais, dados pessoais, duplicidades e referências quebradas.
- Exercitar navegação, consultas e operações manuais na conta de demonstração
  explicitamente autorizada, registrando sequência de mensagens, estados e falhas
  sem extrapolar resultados da demo para a conta REAL.
- Catalogar a filtragem de valores inteiros na interface, a janela de entrada
  antes da virada e o agendamento PENDING → OPEN → liquidação, distinguindo
  restrições do navegador de validações efetivamente observadas no servidor.
- Documentar os pré-requisitos específicos para implementação futura: prontidão do
  canal de ordens, correlação, isolamento de conta e reconciliação de envio ambíguo.

Esta mudança entrega a base verificável de integração. Implementar login,
transportes, streams ou envio/cancelamento de ordens no SDK ficará para mudanças
posteriores. Cadastro, recuperação de senha, OAuth, depósitos, saques, exchange
spot, campanhas, gamificação e copy trading terão apenas classificação de escopo
quando aparecerem na investigação.

## Capabilities

### New Capabilities

- `protocol-catalog`: contrato do inventário verificável de HTTP/SockJS/STOMP,
  suas evidências sanitizadas, cobertura por método do SDK e critérios de prontidão.

### Modified Capabilities

Nenhuma; o projeto ainda não possui specs principais.

## Impact

- Entregas propostas para a fase apply: `docs/protocol/`, catálogo JSON e seu
  esquema, evidências em `tests/fixtures/protocol/`, verificador offline em
  `tools/` e testes proporcionais ao contrato desse verificador.
- Atualizar as referências em `docs/architecture.md`, `docs/roadmap.md`, `README.md`
  e `tests/fixtures/README.md` quando essas entregas forem implementadas.
- Preservar a API pública, `FeatureNotImplementedError`, Python 3.11+, assincronia,
  Pydantic imutável, `Decimal` e datas com fuso; nenhuma dependência de navegador
  será adicionada ao núcleo.
- A coleta ao vivo usa consultas e ações da demo autorizada nesta sessão.
  Qualquer operação exige confirmação observável de ambiente TEST e fica fora
  da suíte automática. Ordens reais, transferências, depósitos e saques não fazem
  parte da investigação; lacunas que dependam deles permanecerão explícitas.
