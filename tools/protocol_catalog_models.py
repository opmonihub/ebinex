"""Immutable documentary manifest models, also the sole JSON Schema source.

The collections intentionally separate observations, client references and gaps.
They are not executable broker configuration or raw protocol parser fixtures.
"""

import re
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
)

_DATE_TIME_TEXT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})"
)


def _require_date_time_text(value: object) -> str:
    """Keep external dates textual; AwareDatetime validates their calendar and timezone."""
    if not isinstance(value, str) or _DATE_TIME_TEXT.fullmatch(value) is None:
        raise ValueError("Expected ISO 8601 date-time text with timezone")
    return value


CollectedAt = Annotated[AwareDatetime, BeforeValidator(_require_date_time_text)]

Text = Annotated[str, Field(min_length=1)]
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9._-]*$")]
Provenance = Literal[
    "observed-traffic", "observed-ui", "public-client", "synthetic", "inference", "unknown"
]
Mode = Literal["OPTION", "RETRACTION_DURATION", "RETRACTION_ENDTIME"]
AccountScope = Literal["public", "TEST", "REAL", "TEST-and-REAL", "unknown"]
TimePrecision = Literal["day", "second", "millisecond"]
InvestigationScope = Literal[
    "TEST/OPTION/M1",
    "TEST/OPTION/M5",
    "TEST/OPTION/M15",
    "TEST/RETRACTION_DURATION",
    "TEST/RETRACTION_ENDTIME",
    "REAL",
]


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class Source(FrozenModel):
    id: Identifier
    locator: Text
    collected_at: CollectedAt
    collected_at_precision: TimePrecision = "second"
    collection_method: Text
    client_version: Text | None
    content_hash: Text | None
    kind: Provenance
    scope: Literal[
        "browser-demo",
        "browser-read-only",
        "native-read-only",
        "native-demo",
        "source-only",
        "offline",
    ]
    fixture_path: Text | None
    environments: tuple[Literal["TEST", "REAL"], ...] = ()
    modes: tuple[Mode, ...] = ()


class Assertion(FrozenModel):
    topic: Text
    statement: Text
    provenance: Provenance
    source_ids: tuple[Identifier, ...]
    validation_layer: Literal["wire", "ui", "client", "inference", "unknown"]


class Conflict(FrozenModel):
    topic: Text
    source_ids: tuple[Identifier, ...]
    material: StrictBool
    resolution: Text | None


class Entry(FrozenModel):
    id: Identifier
    purpose: Text
    account_scope: AccountScope
    modes: tuple[Mode, ...]
    assertions: tuple[Assertion, ...]
    schemas: dict[str, JsonValue]
    side_effects: Text
    correlation: tuple[Text, ...]
    unresolved: tuple[Identifier, ...]
    conflicts: tuple[Conflict, ...]
    validation_status: Literal["unverified", "partial", "verified"]
    python_validation: Literal["unverified", "offline-only", "verified"]
    scope_evidenced: StrictBool
    ready_for_integration: StrictBool


class HttpContract(Entry):
    origin: Text
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
    path: Text
    auth: Text
    parameters: dict[str, JsonValue]


class RealtimeContract(Entry):
    base: Text
    layer: Literal["sockjs", "stomp"]
    command: Text
    direction: Literal["client-to-server", "server-to-client"]
    destination: Text
    parameters: dict[str, JsonValue]
    envelope: Text


class ApplicationEvent(Entry):
    event_name: Text
    contract_ids: tuple[Identifier, ...]
    envelope: Text


class BusinessRule(Entry):
    rule_type: Text
    details: dict[str, JsonValue]


class AssetObservation(FrozenModel):
    id: Identifier
    symbol: Text
    market_status: Literal["OPEN", "CLOSED", "unknown"]
    mode: Mode
    mode_status: Literal["ACTIVE", "INACTIVE", "missing", "unknown"]
    eligible: StrictBool
    timeframes: tuple[Text, ...]
    payout: Text | None
    doji_rule: Text | None
    assertions: tuple[Assertion, ...]


class CoverageDimension(FrozenModel):
    environment: Literal["TEST", "REAL"]
    mode: Mode
    status: Literal["partial", "gap", "not-applicable"]
    gap: Text | None


class SdkCoverage(FrozenModel):
    method: Text
    contract_ids: tuple[Identifier, ...]
    gap: Text | None
    dimensions: tuple[CoverageDimension, ...]
    scoped_gaps: dict[InvestigationScope, Text] = Field(default_factory=dict)


class OpenQuestion(FrozenModel):
    id: Identifier
    question: Text
    affected_ids: tuple[Identifier, ...]
    resolution_criterion: Text
    blocks_readiness: StrictBool
    scopes: tuple[InvestigationScope, ...] = ()


class AdjacentFeature(FrozenModel):
    id: Identifier
    family: Text
    classification: Literal["out-of-scope", "navigation", "alternative-path"]
    source_ids: tuple[Identifier, ...]
    notes: Text


class ProjectionFixture(FrozenModel):
    scenario: Text
    source_ids: tuple[Identifier, ...]
    collected_at: CollectedAt
    collected_at_precision: TimePrecision = "second"
    provenance: Provenance
    transformations: tuple[Text, ...]
    documentary_only: Literal[True]
    projection: JsonValue


class Catalog(FrozenModel):
    schema_version: Literal["1.0"]
    sources: tuple[Source, ...]
    http_contracts: tuple[HttpContract, ...]
    realtime_contracts: tuple[RealtimeContract, ...]
    application_events: tuple[ApplicationEvent, ...]
    business_rules: tuple[BusinessRule, ...]
    asset_observations: tuple[AssetObservation, ...]
    sdk_coverage: tuple[SdkCoverage, ...]
    open_questions: tuple[OpenQuestion, ...]
    adjacent_features: tuple[AdjacentFeature, ...]
