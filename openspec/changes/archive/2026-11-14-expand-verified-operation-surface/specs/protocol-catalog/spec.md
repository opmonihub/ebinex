# Spec Delta

## ADDED Requirements

### Requirement: Operation surface evidence is cataloged

The catalog SHALL registrar contas, modalidades, timeframes, parâmetros e filtros
operacionais observados por fonte e ambiente, distinguindo resposta nativa,
referência estática e inferência.

#### Scenario: Native inventory has inactive modes
- **WHEN** uma resposta autenticada lista uma modalidade INACTIVE
- **THEN** o catálogo preserva a modalidade e o status
- **AND** readiness não a trata como contrato de execução

#### Scenario: Platform services are outside order scope
- **WHEN** os bundles citam exchange, depósito, saque, KYC ou telemetria
- **THEN** o catálogo registra a descoberta como superfície adjacente
- **AND** não a promove a suporte do SDK sem contrato e autorização específicos
