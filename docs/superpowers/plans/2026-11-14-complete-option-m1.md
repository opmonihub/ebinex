# Complete native TEST OPTION/M1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the public SDK order lifecycle using the native TEST contract demonstrated by the exact-ID/history-confirmed order of 2026-11-14.

**Architecture:** Keep domain execution in services, shared ownership in ClientContext, and SockJS/STOMP framing in protocols. Add a narrowly validated execution publisher instead of bypassing the supervisor. Durable journal and exact-ID reconciliation protect every dispatch; token/account authorization replaces the earlier unverified requirement to acquire browser interaction telemetry for this observed TEST contract.

**Tech Stack:** Python 3.11+, asyncio, HTTPX, websockets, Pydantic, Decimal, AES-GCM protected storage, pytest, Ruff, MyPy.

**Spec:** `openspec/changes/implement-option-m1-continuous-session/design.md` and its five delta specs, updated by the user's instruction after the successful native test.

## Global Constraints

- TEST/OPTION/M1 only; no REAL dispatch, browser proof extraction, fabricated telemetry, CAPTCHA/2FA bypass or automatic retry of ambiguous orders.
- Async APIs, frozen Pydantic models, Decimal money, timezone-aware dates, strict MyPy, 100-character lines.
- Standard tests offline; native verification separate and explicitly bounded.
- Persist protected journal before bytes; unknown/rejected/absent-history are distinct; absence never proves NOT_SENT.
- Fix the next target once; minimum 5-second cutoff plus uncertainty/transport budget, monotonic expiry, no retargeting.
- Preserve current workspace edits and private storage. No commit, push, archive or VPS deployment is requested.

## Review Focus

- Concurrent identical signals, cancellation and repeated cancellation must produce at most one transport invocation.
- Crash/cancel during DISPATCHING must survive restart without publication.
- Recovery/account/generation changes while awaiting lock or storage must prevent stale-context dispatch.
- Exact broker/client identities and terminal state must survive out-of-order events and incomplete history.
- USD display label must never be compared as if it were the observed DEFAULT_COIN wire asset USDT.

### Task 1: Native authorization and wire projection

Files: `config.py`, `models/readiness.py`, `_context.py`, `services/_order_wire.py`, focused unit tests. Owner: wire agent.

Interfaces: add `ClientConfig.enable_test_orders: bool = False`; `ReadinessSnapshot.authorization_ready: bool = False`, preserving the existing proof field for compatibility. Order readiness accepts configured TEST native authorization without setting proof_available. `_order_wire.parse_default_asset(document: object) -> str`; `build_option_payload(request: OrderRequest, *, account_id: str, client_order_id: str, entry_at: datetime, price: Decimal, asset: str) -> dict[str, Any]`; `parse_order_event(body: str, *, destination: str, account_id: str) -> Order | None`.

- [ ] Write failing tests for opt-in/TEST scope, raw key/value parameters, USDT asset, CALL/PUT mapping, +2T schedule, numeric price/string invest, no proof, top-level and nested events, malformed/context-mismatched events and redaction.
- [ ] Observe RED, implement the interfaces and preserve offline construction.
- [ ] Run focused pytest, Ruff and MyPy; independent review of the interfaces before integration.

### Task 2: Public execution, journal and supervised recovery

Files: `services/orders.py`, new `services/_execution.py`, `_realtime.py`, client lifecycle only as necessary, focused unit/end-to-end tests. Owner: execution agent.

Interfaces: `orders.place(request, *, timing: OrderTiming | None = None) -> Order`; existing get/wait_result/reconcile remain compatible. Execution consumes Task 1 wire helpers. Add a single narrow supervisor publication method whose final account/generation/readiness/deadline checks run at dispatch; keep generic readiness-probe allowlist intact. Register journal recovery with the supervisor without adding a second reader.

- [ ] Write RED tests for durable DISPATCHING, storage failure before send, duplicate/conflicting/concurrent signals, bounded recovery/queue/deadline, cancellation before/after bytes, exact-ID acceptance and schedule mismatch/unverified errors.
- [ ] Implement one coordinator with single ownership per signal, persistent canonical intent, stable client UUID, secure current asset/price/balance preflight, no automatic replay and bounded authoritative history fallback.
- [ ] Reconcile DISPATCHING/UNKNOWN on connect/recovery as confirmed or explicitly inconclusive; preserve unresolved identity blocks and permit independent new signals after classification. Rejected remains reserved for authoritative evidence; unverified error events remain unknown.
- [ ] Integrate lifecycle without terminal regression, public get/wait_result and sanitized timing/counter diagnostics. Include one fully offline public API scenario through terminal plus recovery/ambiguity.
- [ ] Run focused tests, Ruff/MyPy and independent concurrency/spec review.

### Task 3: Linux validation

Files: `docs/linux-validation.md`, sanitized report and existing cross-platform tests. Owner: platform agent.

- [ ] Inspect the existing WSL failure without modifying the broken distribution or reading private files.
- [ ] Find a non-destructive local Linux validation environment; prepare a separate disposable distribution only if available through standard official tooling and authorized setup, preserving existing distributions. Report concrete external installation requirements before acting on uncertain OS changes.
- [ ] Run protected permission/key/lock/journal/session/restart tests and record real results. Do not label Windows or synthetic tests as Linux evidence. No VPS deployment.

### Task 4: Evidence, public native verification and completion

Files: OpenSpec artifacts/tasks, catalog/schema/fixtures, README/examples, public demo harness, implementation report. Owner: root.

- [ ] Record the demonstrated native order and revise the proof gate precisely for TEST native authorization, without claiming official or universal support.
- [ ] Replace the experimental lower-level probe in the final demo harness with public `orders.place`, explicit limits and persistent journal. Verify negative REAL/opt-in/cap tests offline.
- [ ] Run a bounded native public API scenario on distinct eligible assets, verify exact identities, acceptance, original target, terminal and history; perform no ambiguous retries.
- [ ] Verify public M1 API and protected process restart independently. Record the completed 60-minute observation and remaining limitations accurately.
- [ ] Run all required uv/pytest/Ruff/MyPy/build/catalog/schema/OpenSpec/link checks; obtain independent final review. Mark only fully completed tasks using fresh CLI source locations. Do not archive automatically.

## Execution ledger

- Ruling: continue in the shared checkout on a dedicated branch, preserving all pre-existing uncommitted work; a clean linked worktree would omit the implementation under review.
- Ruling: latest user instruction authorizes revising the implementation gate to the observed TEST native session/account contract; it does not authorize fabricated interaction telemetry or REAL execution.
- Baseline: one lower-level native TEST order accepted without proof, exact history match, 11:27–11:28 UTC, LOSE. Public API remains pending at plan start.
