# Spec Delta

## MODIFIED Requirements

### Requirement: Catalog delivery preserves scaffold behavior

Cataloging alone SHALL preserve existing public API and runtime behavior.
Documentary evidence and fixture replay SHALL NOT count as implementation.
Operational claims SHALL require separate native implementation and scoped
homologation evidence. Catalog tools SHALL NOT introduce a browser dependency
into the SDK runtime.

#### Scenario: Discovery completes before SDK integration
- **WHEN** catalog artifacts and offline checks are complete
- **THEN** pending SDK operations retain their existing not-implemented behavior
- **AND** documentation describes catalog coverage separately from operational support

#### Scenario: Native integration follows discovery
- **WHEN** a later integration implements and homologates Python operations in TEST/OPTION/M1
- **THEN** coverage may describe those operations as operational within that evidenced scope
- **AND** unresolved operations, modes and environments retain explicit limitations
- **AND** browser observations or offline fixtures alone do not justify that claim
