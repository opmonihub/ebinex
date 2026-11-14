# demo-homologation Specification

## Purpose

Definir evidências verificáveis para homologar o fluxo Python TEST/OPTION/M1,
mantendo separados descoberta no navegador, testes offline e integração real.

## Requirements

### Requirement: Evidence preserves scope and provenance

The project SHALL registrar origem, data, versão/hash quando disponível,
ambiente, modalidade e natureza de cada evidência. Observação no navegador,
fixture sintética e integração Python SHALL ser distintas. O catálogo SHALL
avaliar pendências no recorte TEST/OPTION/M1 sem extrapolar para REAL.

#### Scenario: Recent investigation is incorporated
- **WHEN** inventário, candles, histórico, heartbeat e reconexão desta sessão são catalogados
- **THEN** amostras e limites observados são preservados sem valores privados
- **AND** mudanças temporais de elegibilidade/payout/doji não viram constantes de protocolo
- **AND** projeção documental não é apresentada como frame bruto de parser

### Requirement: Native execution gates are demonstrable

The project SHALL declarar homologação nativa de ordens somente após comprovar
autenticação Python, autorização TEST pelo contrato nativo observado e reconciliação por identidade.
Impedimento em qualquer marco SHALL manter a etapa correspondente incompleta,
mesmo quando consultas, testes offline ou operações pelo navegador funcionam.

#### Scenario: Native execution authorization is unresolved
- **WHEN** não existe contrato nativo TEST comprovado para autorização da ordem
- **THEN** o relatório apresenta ordens bloqueadas e as tarefas de envio/homologação permanecem pendentes
- **AND** um provider injetável ou uma ordem feita pela UI não encerra o marco

#### Scenario: TEST native order is accepted without browser proof
- **WHEN** uma ordem nativa sem interactionProof é aceita e conferida por identidade, histórico e agenda
- **THEN** a evidência pode validar esse contrato TEST para implementação com opt-in explícito
- **AND** a homologação pública ainda exige executar orders.place, sem promover o diagnóstico inferior a teste da fachada
- **AND** não se afirma suporte oficial, REAL ou dispensa universal de prova

### Requirement: Default verification is offline

The project SHALL manter a suíte padrão sem acesso à corretora e sem ordens.
Testes reais de consulta SHALL exigir ativação explícita e marcador integration.
Envios demo SHALL ocorrer somente por roteiro manual opt-in com confirmação
observável TEST e limites explícitos de quantidade e valor; REAL fica excluído.

#### Scenario: Standard test commands run
- **WHEN** o desenvolvedor executa pytest e os checks padrão do repositório
- **THEN** nenhum login, conexão com a corretora ou ordem é realizado
- **AND** fakes/simulações são identificados e não contam como homologação real

#### Scenario: Manual demo execution is enabled
- **WHEN** o operador configura limites e ativa o roteiro de ordens
- **THEN** cada execução confirma TEST, pré-requisitos e prazo antes de enviar
- **AND** resultados efetivos são registrados sem tentar forçar WIN/LOSE/doji

### Requirement: Recovery and timing acceptance

The project SHALL testar offline prazos, saltos de relógio, heartbeat, falhas,
cancelamento, duplicação, restart e ambiguidade. Homologação nativa SHALL medir
recuperação e retomada protegida, observar sessão por ao menos 60 minutos e
demonstrar que sinal vencido não é enviado nem retargetado.

#### Scenario: Recovery occurs before or after deadline
- **WHEN** testes controlados restauram prontidão antes e depois do prazo
- **THEN** o primeiro caso permite apenas o alvo original e o segundo termina sem envio
- **AND** falha após início de dispatch preserva resultado desconhecido sem retry

#### Scenario: Native session observation ends
- **WHEN** o período de observação e o restart nativo terminam
- **THEN** o relatório mostra duração, contas/ambiente por aliases, prontidão e tempos medidos
- **AND** renovação natural só é declarada validada se realmente observada
- **AND** p50/p95 incluem tamanho da amostra e não são inferidos de uma única reconexão

### Requirement: Readiness report is granular and portable

The project SHALL publicar cobertura por método e etapa, distinguindo
implementado, testado offline, homologado nativamente e bloqueado. Declaração
de modo VPS homologado SHALL exigir cenário equivalente em Linux, com chave,
permissões, restart e journal verificados, sem exigir implantação nesta mudança.

#### Scenario: Only native queries are available
- **WHEN** autenticação, ativos e candles passam, mas ordens ainda não
- **THEN** o relatório declara somente essas etapas homologadas
- **AND** métodos pendentes continuam explícitos e não retornam sucesso simulado

#### Scenario: Windows passes but Linux has not been exercised
- **WHEN** restauração funciona no ambiente local sem execução equivalente em Linux
- **THEN** o modo VPS é descrito como planejado ou pendente de validação Linux
- **AND** nenhum serviço remoto é implantado implicitamente

### Requirement: Each expansion has an evidence gate

The SDK SHALL exigir um relatório sanitizado separado para cada modalidade e
timeframe novo, contendo contexto TEST, contrato observado, limites, aceitação,
liquidação e confronto histórico antes de marcar a expansão como homologada.

#### Scenario: UI exposes a new operation
- **WHEN** a UI mostra Retração ou um timeframe adicional
- **THEN** isso é registrado como descoberta visual
- **AND** a homologação permanece bloqueada até tráfego nativo e histórico confirmarem o contrato

### Requirement: Homologation remains bounded and non-REAL

The harness SHALL limitar valor, quantidade, conta TEST e ativos elegíveis por
execução, preservando tentativas ambíguas e proibindo contas REAL, fundos,
depósitos, saques e automação de KYC.

#### Scenario: A REAL account is selected
- **WHEN** o contexto da execução não é TEST
- **THEN** o harness encerra antes de bytes de publicação
- **AND** o relatório registra a recusa sem enviar ordem
