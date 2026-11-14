# Proposal

## Why

The platform exposes more than the SDK currently executes: it lists REAL and TEST accounts, three operation modes, M1/M5/M15 configurations, additional exchange and funding capabilities, and worker logic for H1/D1. The native TEST evidence confirms only the current OPTION/M1 path, so the SDK needs an evidence-first surface for discovery and a gated plan for any expansion.

## What Changes

- Add a read-only operation-surface model covering account environments, asset modes, active statuses and available timeframes.
- Record native `/parameters`, `/orders/availableSymbols`, `/users/listAccounts` and operation-filter observations without persisting private values.
- Expose account switching only for confirmed TEST accounts; keep REAL visible for inspection and blocked for order publication.
- Generalize market queries and candle streams to active M5/M15 contracts only after native validation; do not infer H1/D1 support from worker code alone.
- Define separate evidence gates for OPTION, RETRACTION_DURATION and RETRACTION_ENDTIME before adding execution payloads.
- Keep exchange/spot, deposit, withdrawal, KYC and telemetry outside the order SDK until their contracts and authorization boundaries are independently verified.
- Add bounded opt-in homologation scenarios for each newly evidenced mode/timeframe; standard tests remain offline and no REAL order is sent.

## Capabilities

### New Capabilities

- `operation-surface`: Read-only account, asset-mode, timeframe and platform-operation discovery with provenance and scope.

### Modified Capabilities

- `openspec/specs/option-m1-execution`: Extend execution eligibility only for modes/timeframes that have native contracts, preserving TEST-only authorization and the no-retry journal rules.
- `openspec/specs/demo-homologation`: Require a separate native evidence gate and bounded report for every added mode/timeframe; UI visibility or static worker code alone is insufficient.
- `openspec/specs/protocol-catalog`: Record the newly observed account, parameter and operation-filter surfaces while retaining unresolved and out-of-scope classifications.

## Impact

Affected areas are `models`, `services/accounts.py`, `services/market.py`, `services/orders.py`, readiness/context, protocol catalog tooling, native read-only probes, fixtures and documentation. No new dependency or browser runtime coupling is intended. REAL order publication, financial movements and KYC automation remain explicitly out of scope.
