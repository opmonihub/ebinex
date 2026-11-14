# operation-surface Specification

## Purpose

Descrever de forma segura quais contas, ativos, modalidades e timeframes a
plataforma realmente expõe em cada sessão, separando observação de autorização
para envio e mantendo lacunas verificáveis para futuras integrações.

## ADDED Requirements

### Requirement: Account environments are explicit

The SDK SHALL listar ambientes e identidades de conta observados, distinguindo
TEST de REAL e impedindo que uma conta REAL seja usada para publicação.

#### Scenario: TEST and REAL accounts are returned
- **WHEN** a sessão autenticada consulta suas contas
- **THEN** a projeção informa o ambiente de cada conta sem expor identificadores privados
- **AND** apenas uma conta TEST confirmada pode ser selecionada para execução

### Requirement: Mode and timeframe availability is dynamic

The SDK SHALL projetar por ativo o status e os timeframes de OPTION,
RETRACTION_DURATION e RETRACTION_ENDTIME sem usar allowlist fixa.

#### Scenario: Retraction is listed but inactive
- **WHEN** o inventário informa uma modalidade de retração INACTIVE
- **THEN** a consulta preserva sua presença e status
- **AND** nenhuma execução é liberada para essa modalidade

#### Scenario: Active OPTION timeframes are observed
- **WHEN** a configuração nativa informa M1, M5 ou M15 ativos
- **THEN** o SDK retorna somente os timeframes observados para aquele ativo e modalidade
- **AND** H1/D1 encontrados apenas em código estático não são tratados como evidência

### Requirement: Discovery reports provenance and scope

The SDK SHALL permitir que relatórios sanitizados indiquem fonte, ambiente,
horário, escopo e limitações de cada descoberta sem persistir tokens, contas ou
conteúdo privado.

#### Scenario: Static bundle differs from native configuration
- **WHEN** um bundle menciona um timeframe ausente da resposta nativa
- **THEN** o relatório classifica a menção como fonte estática não confirmada
- **AND** o timeframe permanece bloqueado para execução

### Requirement: Account switching preserves execution safety

The SDK SHALL bloquear troca de conta durante tentativas ativas, invalidar a
geração anterior e reconstruir prontidão e journal para a nova conta TEST.

#### Scenario: Switching during an active attempt
- **WHEN** há uma tentativa em execução ou ambígua
- **THEN** a troca é recusada sem alterar sua identidade ou contexto
- **AND** a conta anterior continua disponível para reconciliação
