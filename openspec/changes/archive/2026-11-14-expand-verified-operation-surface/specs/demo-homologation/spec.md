# Spec Delta

## ADDED Requirements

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
