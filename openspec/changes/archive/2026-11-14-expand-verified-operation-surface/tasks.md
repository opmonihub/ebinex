# Tasks

## 1. Native surface evidence

- [x] 1.1 Add a sanitized native probe for account environments, asset modes, active statuses and timeframes; verify it records counts and scopes without IDs, balances or tokens.
- [x] 1.2 Capture `/parameters` and `/report/operationFilters` shapes under TEST; verify unknown fields stay unresolved and the report distinguishes native responses from static bundle references.
- [x] 1.3 Add fixtures and catalog entries for the operation surface; verify `uv run python tools/validate_protocol_catalog.py --check-schema` passes.

## 2. Read-only SDK contracts

- [x] 2.1 Add immutable account/mode/timeframe surface models and a public read-only projection; verify REAL is visible for inspection while execution readiness remains TEST-only.
- [x] 2.2 Extend account selection to preserve generation, journal binding and active-attempt locks; verify switching TEST accounts offline and rejecting REAL selection without transport publication.
- [x] 2.3 Extend market query/stream contracts for natively active M5/M15 only; verify unsupported H1/D1 and inactive retraction modes fail with typed errors rather than empty success.
- [x] 2.4 Document operation-surface fields, provenance and the difference between discovery and execution; verify links and examples remain offline by default.

## 3. Evidence gates for execution expansion

- [x] 3.1 Define per-mode/timeframe wire fixtures and parser contracts for any newly observed OPTION M5/M15 or retraction payload; verify malformed, context-mismatched and schedule-divergent events fail closed.
- [x] 3.2 Add bounded TEST homologation harnesses with explicit value/quantity limits for each newly evidenced mode/timeframe; verify no REAL, funding, KYC or ambiguous retry path exists.
- [x] 3.3 Preserve existing journal, deadline, deduplication and reconciliation guarantees across expanded execution; verify crash/cancel/unknown scenarios remain green.

## 4. Integration verification

- [x] 4.1 Resolve whether H1/D1 worker branches and operation filters have an active native server contract; verify the result is recorded as confirmed or explicitly unsupported.
- [x] 4.2 Run the complete offline suite, catalog/schema validation, type/lint/format checks and build; verify no private data enters reports or fixtures.

## Workflow follow-up

- Archive the change only after the evidence gates and integration verification are complete.
