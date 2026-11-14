# Design

## Context

See `proposal.md`. The current SDK has a verified TEST/OPTION/M1 execution path.
Native read-only observation found REAL and TEST accounts, 37 assets, six active
OPTION assets, M1/M5/M15 configuration, inactive retraction modes, and adjacent
funding/KYC/exchange parameters. Static bundles also mention H1/D1, which is not
native evidence. The existing journal, readiness and no-retry rules are mandatory.

## Goals / Non-Goals

**Goals:**

- Provide a sanitized, source-aware operation-surface projection.
- Separate read-only availability from execution eligibility.
- Establish repeatable evidence gates for M5/M15 and retraction modes.
- Preserve TEST-only order safety and account-generation isolation.

**Non-Goals:**

- Publishing REAL orders or moving funds.
- Automating deposits, withdrawals, KYC, 2FA or CAPTCHA.
- Treating static JavaScript worker branches as server support.

## Decisions

- **Use one dynamic surface model:** account environments, asset modes and timeframes are returned together so callers cannot infer eligibility from a symbol list alone. A separate operation-filter projection retains unknown fields as unresolved.
- **Keep execution gates stricter than discovery:** a timeframe may be queried and streamed before it can be sent. Existing `orders.place` safety checks remain the final gate.
- **Require native evidence per dimension:** each mode/timeframe gets its own sanitized fixture and report. Browser visuals and bundle strings are provenance only.
- **Keep REAL inspectable but non-operational:** account listing may show REAL, while selection for execution and all dispatch paths reject it. TEST account switching increments generation and revalidates stores.
- **Prefer additive APIs:** extend models and read-only services without changing existing M1 behavior. Unsupported modes raise typed errors rather than returning empty success.

## Risks / Trade-offs

- [Configuration changes while cached] → Attach generation/TTL to projections and revalidate immediately before any new dispatch.
- [Static worker supports more timeframes than server] → Keep static findings unverified until native response, event and history agree.
- [Retraction payload differs from OPTION] → Implement separate wire builders and fixtures; never reuse OPTION fields by analogy.
- [Account switching strands a journal] → Block active switches, preserve the old journal, and require explicit reconciliation before new dispatch.
- [Adjacent funding endpoints expose sensitive data] → Keep them out of the SDK scope and sanitize all reports to booleans, counts and public configuration.

## Migration Plan

1. Add read-only operation-surface models and fixtures from native TEST observations.
2. Extend catalog and readiness projections without enabling new order paths.
3. Validate M5/M15 independently, then homologate one bounded TEST asset at a time if a native payload exists.
4. Investigate retraction modes separately; ship no execution support when status is inactive or the contract remains unresolved.
5. Roll back by disabling new surface fields and preserving all journals; never delete ambiguous attempts.

## Open Questions

- Whether H1/D1 worker branches correspond to any active server configuration or only historical/adjacent flows.
- Which authenticated shape `/report/operationFilters` returns for accounts with additional operation history.
