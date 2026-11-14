"""Safe history projection and explicit reconciliation outcomes."""

from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, Field

from ebinex_sdk.exceptions import OrderSubmissionUnknownError
from ebinex_sdk.models.base import SDKModel
from ebinex_sdk.models.order import Order


class HistoricalOrder(Order):
    broker_created_at: AwareDatetime | None = None
    accepted_end_at: AwareDatetime | None = None


class ReconciliationStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    INCONCLUSIVE = "INCONCLUSIVE"


class ReconciliationResult(SDKModel):
    status: ReconciliationStatus
    reason: Literal[
        "authoritative_match",
        "no_authoritative_match",
        "conflicting_identity",
        "authoritative_rejection",
        "terminal_not_observed",
    ]
    order: Order | None = Field(default=None, repr=False)
    complete: bool = False
    pages_examined: int = Field(default=0, ge=0)


class ReconciliationInconclusiveError(OrderSubmissionUnknownError):
    """A bounded search cannot prove whether an order exists or settled."""

    def __init__(self, result: ReconciliationResult) -> None:
        self.result = result
        super().__init__(
            "Order reconciliation is inconclusive; automatic resubmission is forbidden."
        )
