# Spec Delta

## ADDED Requirements

### Requirement: Expanded execution requires a native contract

The SDK SHALL liberar execução além de OPTION/M1 somente quando o ativo,
modalidade, timeframe, payload, autorização e reconciliação tiverem evidência
nativa própria no ambiente TEST.

#### Scenario: M5 or M15 is configured but not homologated
- **WHEN** o inventário mostra M5 ou M15 disponíveis para OPTION
- **THEN** consultas de candles podem usar o timeframe observado
- **AND** `place` continua recusando o timeframe até a homologação do payload e agenda

#### Scenario: Retraction lacks an active native contract
- **WHEN** RETRACTION_DURATION ou RETRACTION_ENDTIME aparece INACTIVE ou sem payload confirmado
- **THEN** a modalidade permanece consultável como descoberta
- **AND** nenhuma ordem é publicada para ela

### Requirement: Existing execution safety applies to every expansion

The SDK SHALL reutilizar conta TEST, journal durável, deadline, identidade
estável, reconciliação exata e proibição de retry para qualquer novo modo ou
timeframe liberado posteriormente.

#### Scenario: New mode has an ambiguous dispatch
- **WHEN** uma publicação homologada para novo modo perde confirmação após DISPATCHING
- **THEN** a tentativa fica UNKNOWN e bloqueia sua própria identidade
- **AND** uma nova vela ou identidade não é escolhida automaticamente
