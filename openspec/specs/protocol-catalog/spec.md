# protocol-catalog Specification

## Purpose

Provide a traceable catalog of the Ebinex HTTP and realtime contracts needed by
the SDK, with sanitized evidence, explicit uncertainty and verifiable readiness
for later integration work.

## Requirements

### Requirement: Evidence provenance is explicit

Each catalog assertion SHALL identify its evidence as observed traffic, public
client reference, inference or unknown. Evidence SHALL include collection time
with timezone, source locator, collection method and available client version or
content hash. A public client reference SHALL NOT imply server or SDK validation.

#### Scenario: A destination exists only in a public bundle
- **WHEN** a destination is extracted from a public client without a matching capture
- **THEN** its provenance is a public client reference
- **AND** wire behavior and Python compatibility remain unverified

#### Scenario: Client versions disagree
- **WHEN** two sources contain different heartbeat or destination definitions
- **THEN** both assertions retain their source and version
- **AND** the conflict remains explicit until the active path is evidenced

### Requirement: HTTP contracts describe the wire interface

Each HTTP entry SHALL identify its stable ID, origin, method, parameterized path,
purpose, authentication and account scope, query/header/body field schemas,
response and error schemas, side effects and unresolved fields. Unknown values
SHALL be marked explicitly rather than replaced with guessed endpoints or data.

#### Scenario: A historical candle query is cataloged
- **WHEN** a historical candle request is recorded
- **THEN** its symbol, timeframe, time units, range boundaries and pagination fields are identified
- **AND** an unverified boundary or unit is recorded as unresolved

#### Scenario: A lookup endpoint has not been discovered
- **WHEN** an SDK method has no evidenced lookup route
- **THEN** the catalog records the gap
- **AND** it does not invent a REST resource from the SDK method name

### Requirement: Realtime layers and message directions are distinct

Realtime entries SHALL distinguish the SockJS base and transport negotiation,
STOMP commands, subscriptions, publication destinations and application events.
They SHALL record destination parameters, direction, envelope, correlation fields,
account scope and unresolved framing details separately.

#### Scenario: A destination supports both subscription and publication
- **WHEN** a public client subscribes and publishes to the same readiness destination
- **THEN** the catalog describes the two directions separately
- **AND** a subscription is not described as an order submission

#### Scenario: Message envelopes differ by channel
- **WHEN** a graph event and an execution response use different JSON envelopes
- **THEN** each channel retains its own envelope definition and evidence

### Requirement: Asset availability is mode-specific

The catalog SHALL distinguish listed assets from assets eligible for a requested
mode. It SHALL preserve market status and each mode's status, timeframes, payout
and doji rule. Eligibility SHALL require an open market and an active mode;
missing or unknown configuration SHALL NOT establish eligibility.

#### Scenario: An open asset has an inactive option mode
- **WHEN** an asset is OPEN but its OPTION configuration is INACTIVE
- **THEN** it remains in the complete asset inventory
- **AND** it is excluded from the inventory eligible for OPTION

#### Scenario: Similar asset names have different availability
- **WHEN** BTCUSDT is inactive for OPTION and BTCUSDX is active
- **THEN** their identities and availability remain distinct
- **AND** a display name does not replace the protocol symbol

### Requirement: Connection readiness has its own contract

The catalog SHALL describe transport opening, STOMP connection, negotiated
heartbeats, readiness probes, receipt/nonce correlation, timeouts, subscription
restoration and cleanup. It SHALL distinguish socket availability from readiness
to use an application channel and record which lifecycle details lack evidence.

#### Scenario: Transport is connected but readiness is unconfirmed
- **WHEN** a STOMP session exists without the required channel acknowledgment
- **THEN** the catalog does not treat that channel as ready
- **AND** its acknowledgment criteria remain part of the contract

#### Scenario: A connection is replaced
- **WHEN** a reconnect or resume flow is documented
- **THEN** the catalog identifies subscription restoration, stale message rejection and cleanup expectations
- **AND** client retry constants are not labeled as server guarantees

### Requirement: Account context is preserved

Account-scoped contracts SHALL identify account selection, environment, account
identifiers and isolation across requests, subscriptions, events and reconnects.
Unknown scope SHALL prevent a contract from being marked ready. A browser account
switch SHALL NOT imply a dedicated server endpoint without evidence.

#### Scenario: An account changes while a response is pending
- **WHEN** a capture or public client describes a response belonging to an earlier account context
- **THEN** the catalog records the correlation or rejection mechanism
- **AND** it does not merge the response into the new account's evidence

### Requirement: SDK coverage includes gaps

The catalog SHALL map every current public service operation and client lifecycle
operation to contract IDs or an explicit gap. Coverage SHALL distinguish TEST and
REAL environments and OPTION, RETRACTION_DURATION and RETRACTION_ENDTIME modes
where applicable. Out-of-scope platform features SHALL be classified separately.

#### Scenario: Only one order mode has partial evidence
- **WHEN** one mode has a known payload and another has no capture
- **THEN** the coverage matrix retains the difference
- **AND** it does not claim universal order support

#### Scenario: A platform endpoint is outside the SDK objective
- **WHEN** discovery finds deposits, password changes or gamification routes
- **THEN** the inventory identifies their scope classification
- **AND** the entry does not authorize exercising that flow

### Requirement: Order uncertainty remains visible

Order-related entries SHALL separate publication, acceptance, broker identity,
state transitions, settlement and reconciliation. They SHALL describe correlation
and ambiguous outcomes without assuming idempotency. Missing reconciliation or
required interaction-proof support SHALL block readiness for order integration.

#### Scenario: An order publication has no conclusive response
- **WHEN** evidence shows a timeout or connection loss after publication
- **THEN** the catalog represents the outcome as unknown
- **AND** it does not prescribe automatic republication or a guessed broker ID

#### Scenario: Client fields include an interaction proof
- **WHEN** a public payload contains an interaction-proof field
- **THEN** the catalog marks its supported acquisition and server requirements as unresolved until evidenced
- **AND** no bypass or fabricated trusted interaction is proposed

### Requirement: Order amount restrictions retain their validation layer

The catalog SHALL record accepted input formats, rejected formats, normalization
and wire types with their environment and mode. Browser filtering SHALL remain
distinct from server validation. An integer-only investment control SHALL NOT
establish integer precision for other monetary fields or server rejection of
fractional investments without wire evidence.

#### Scenario: A fractional input is filtered before submission
- **WHEN** the browser refuses a decimal string and retains the previous integer
- **THEN** the catalog identifies the rejected text and retained value as UI observations
- **AND** it leaves the server's fractional-amount validation unresolved

#### Scenario: Investment types differ between messages
- **WHEN** an integer investment is sent as a string and acknowledged as a number
- **THEN** the catalog retains both wire types and their channel provenance
- **AND** it does not replace the SDK's Decimal monetary model with binary floating point

### Requirement: Entry windows and candle schedules are explicit

The catalog SHALL distinguish publication, acknowledgment, scheduled start/end,
OPEN and settlement timestamps. Entry-window evidence SHALL identify mode,
timeframe, clock source, client threshold and observed transitions. A client
formula SHALL NOT imply universal server behavior, and event arrival time SHALL
NOT replace the broker's scheduled time.

#### Scenario: The interface locks near a candle boundary
- **WHEN** both action buttons become disabled in the final OPTION entry window
- **THEN** the catalog records the clock and observed enabled/disabled boundary
- **AND** no server rejection is claimed for a request that was never submitted

#### Scenario: An accepted order waits for the next candle
- **WHEN** an acknowledgment reports PENDING with a future candleStartTime
- **THEN** acceptance and entry remain separate lifecycle phases
- **AND** the catalog compares scheduled times with subsequent OPEN and terminal events

#### Scenario: An order is accepted closer to the entry cutoff
- **WHEN** a normal demo submission is accepted before the observed lock
- **THEN** its remaining time and target candle are recorded separately
- **AND** the evidence does not establish acceptance inside the blocked interval

### Requirement: Evidence is sanitized before persistence

Persisted evidence and reports SHALL exclude credentials, token values, cookies,
personal identifiers and real account statements. Field names and replaceable
structure SHALL be retained with synthetic placeholders. Raw authenticated HARs,
secret-bearing URLs and unsanitized source excerpts SHALL NOT enter the repository.

#### Scenario: An authenticated connection URL is encountered
- **WHEN** a source or capture includes a credential-bearing query parameter
- **THEN** only its parameter name and redacted structure are retained
- **AND** the credential is absent from files and validation output

#### Scenario: Fixture provenance is synthetic
- **WHEN** sample values are invented to illustrate an evidenced structure
- **THEN** the fixture is labeled synthetic
- **AND** it is not accepted as proof of observed wire behavior

### Requirement: Collection is authorized and reproducible

The collection workflow SHALL prefer structured inspection and record its tools,
limitations and sanitized reproduction steps. Mutating demo actions SHALL require
explicit authorization and observable TEST account context. It SHALL NOT execute
real orders or financial movements, access stored secrets, bypass CAPTCHA/2FA or
include demo mutations in the default automated test suite.

#### Scenario: Browser automation cannot attach to the existing session
- **WHEN** the current browser has no available debugging connection
- **THEN** the workflow records that limitation and retains source-only assertions as unverified
- **AND** it does not extract session secrets or silently restart the user's browser

#### Scenario: A demo action is authorized
- **WHEN** a user authorizes demo behavior discovery and the active account is observably TEST
- **THEN** the workflow may execute the scoped demo action and record its sanitized behavior
- **AND** that evidence is labeled TEST and does not establish REAL support

#### Scenario: Account context cannot be confirmed
- **WHEN** a proposed demo action has missing, stale or REAL account context
- **THEN** no order or cancellation is executed
- **AND** the dependent observation remains blocked

### Requirement: Catalog validation works offline

The validator SHALL check schema conformance, unique IDs, parameterized route
identity, evidence and fixture references, coverage completeness and readiness
consistency without accessing the network or credentials. It SHALL return nonzero
for invalid entries and identify errors by safe entry ID or field path.

#### Scenario: Two entries duplicate an HTTP contract
- **WHEN** origin, method, normalized path and account scope identify the same contract
- **THEN** validation reports the duplicate IDs
- **AND** variants are represented within one contract or given an explicit distinct scope

#### Scenario: A fixture reference is missing
- **WHEN** a catalog entry references a nonexistent evidence file
- **THEN** validation fails with the entry ID and missing reference
- **AND** it performs no live request to compensate

### Requirement: Readiness is separate from structural validity

Each entry SHALL expose its validation status, unresolved questions and readiness
for later integration. Readiness SHALL require complete required fields, evidenced
account scope, no unresolved material conflicts and sanitized evidence appropriate
to the claim. A structurally valid incomplete catalog SHALL remain publishable
as incomplete; a readiness check SHALL fail for requested blocked entries.

#### Scenario: A well-formed entry has source evidence only
- **WHEN** structural validation succeeds but live behavior remains unknown
- **THEN** the entry retains its unverified or partial status
- **AND** a request to require integration readiness fails for that entry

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
